import json
import os
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from butler.core.hybrid_fallbacks import dispatch_fallback
from butler.core.hybrid_hub import HybridHub

PROGRAMS_DIR = Path(__file__).resolve().parents[2] / "programs"
MODULE_NAMES = ("hybrid_compute", "hybrid_crypto", "hybrid_net")
SAFE_RUNTIME_METHODS = {
    "hybrid_compute": ("factorize", "fibonacci"),
    "hybrid_crypto": ("hash_sha256",),
    "hybrid_net": ("check_network", "batch_ping"),
}


def _load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _contract(module_name):
    return _load_json(PROGRAMS_DIR / module_name / "contract.json")


def _safe_cases():
    cases = []
    for module_name, method_names in SAFE_RUNTIME_METHODS.items():
        contract = _contract(module_name)
        for method_name in method_names:
            for index, case in enumerate(contract["methods"][method_name]["cases"]):
                cases.append(
                    pytest.param(
                        module_name,
                        method_name,
                        case,
                        id=f"{module_name}-{method_name}-{index}",
                    )
                )
    return cases


SAFE_CASES = _safe_cases()


@pytest.mark.parametrize("module_name", MODULE_NAMES)
def test_contract_matches_manifest_and_validates_schemas_and_cases(module_name):
    manifest = _load_json(PROGRAMS_DIR / module_name / "manifest.json")
    contract = _contract(module_name)

    assert contract["module"] == manifest["name"] == module_name
    assert contract["$schema"] == Draft202012Validator.META_SCHEMA["$id"]
    assert sorted(contract["methods"]) == sorted(manifest["methods"])

    for method_contract in contract["methods"].values():
        params_schema = method_contract["params"]
        result_schema = method_contract["result"]
        assert params_schema.get("type") == "object"
        Draft202012Validator.check_schema(params_schema)
        Draft202012Validator.check_schema(result_schema)

        params_validator = Draft202012Validator(params_schema)
        result_validator = Draft202012Validator(result_schema)
        cases = method_contract["cases"]
        assert isinstance(cases, list) and cases
        for case in cases:
            params_validator.validate(case["params"])
            result_validator.validate(case["result"])


@pytest.mark.parametrize("module_name,method_name,case", SAFE_CASES)
def test_safe_python_fallback_cases(module_name, method_name, case):
    result = dispatch_fallback(method_name, case["params"])
    result_schema = _contract(module_name)["methods"][method_name]["result"]

    Draft202012Validator(result_schema).validate(result)
    assert result == case["result"]


@pytest.mark.native_contract
@pytest.mark.parametrize("module_name,method_name,case", SAFE_CASES)
def test_safe_native_cases_when_already_built(module_name, method_name, case):
    manifest = _load_json(PROGRAMS_DIR / module_name / "manifest.json")
    executable = PROGRAMS_DIR / module_name / manifest["executable"]
    if not executable.is_file() or not os.access(executable, os.X_OK):
        pytest.skip(f"native executable is not built: {executable}")

    hub = HybridHub(programs_dir=str(PROGRAMS_DIR), fallback_enabled=False)
    try:
        envelope = hub.call(method_name, case["params"], module=module_name, timeout=5)
    finally:
        hub.stop()

    assert envelope["ok"] is True, envelope
    assert envelope["module"] == module_name
    assert envelope["via"] == f"native:{manifest['language']}"
    assert envelope["via"] != "fallback"

    result_schema = _contract(module_name)["methods"][method_name]["result"]
    Draft202012Validator(result_schema).validate(envelope["result"])
    assert envelope["result"] == case["result"]


@pytest.mark.native_contract
def test_native_generate_key_matches_contract():
    module_name = "hybrid_crypto"
    manifest = _load_json(PROGRAMS_DIR / module_name / "manifest.json")
    executable = PROGRAMS_DIR / module_name / manifest["executable"]
    if not executable.is_file() or not os.access(executable, os.X_OK):
        pytest.skip(f"native executable is not built: {executable}")

    hub = HybridHub(programs_dir=str(PROGRAMS_DIR), fallback_enabled=False)
    try:
        envelope = hub.call("generate_key", {}, module=module_name, timeout=5)
    finally:
        hub.stop()

    assert envelope["ok"] is True, envelope
    assert envelope["via"] == "native:rust"
    result_schema = _contract(module_name)["methods"]["generate_key"]["result"]
    Draft202012Validator(result_schema).validate(envelope["result"])
    assert envelope["result"]["key"] != "0" * 64
    assert envelope["result"]["nonce"] != "0" * 24
