import json
import shutil
import subprocess
from pathlib import Path

import pytest

from butler.core.e2e_crypto import decrypt_payload, encrypt_payload


@pytest.mark.skipif(
    shutil.which("node") is None, reason="Node.js is required for WebCrypto interop"
)
def test_remote_javascript_webcrypto_interoperates_with_python(tmp_path):
    secret = "webcrypto-interop-test-secret-0123456789"
    source = tmp_path / "interop.cjs"
    incoming = encrypt_payload({"response": "Python 到浏览器"}, secret, context="rest")
    remote_path = Path(__file__).resolve().parents[2] / "butler/core/remote/remote.js"
    remote_js = json.dumps(remote_path.read_text(encoding="utf-8"))
    source.write_text(
        f"""
const fs = require('node:fs');
const vm = require('node:vm');
const {{ webcrypto }} = require('node:crypto');
const element = () => ({{ value: '', addEventListener() {{}}, classList: {{ add() {{}}, remove() {{}} }} }});
const storage = new Map();
const context = {{
  console,
  crypto: webcrypto,
  TextEncoder,
  TextDecoder,
  Uint8Array,
  JSON,
  Promise,
  btoa,
  atob,
  window: {{ isSecureContext: true }},
  navigator: {{}},
  document: {{ querySelector() {{ return element(); }} }},
  sessionStorage: {{
    getItem(key) {{ return storage.get(key) || null; }},
    setItem(key, value) {{ storage.set(key, value); }}
  }}
}};
vm.createContext(context);
vm.runInContext({remote_js}, context);
(async () => {{
  const outgoing = await context.encryptPayload({{ message: '浏览器到 Python' }}, {json.dumps(secret)});
  const decrypted = await context.decryptPayload({json.dumps(incoming)}, {json.dumps(secret)});
  process.stdout.write(JSON.stringify({{ outgoing, decrypted }}));
}})().catch(error => {{ console.error(error); process.exit(1); }});
""",
        encoding="utf-8",
    )

    completed = subprocess.run(
        ["node", str(source)],
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )
    result = json.loads(completed.stdout)

    assert decrypt_payload(result["outgoing"], secret, context="rest") == {
        "message": "浏览器到 Python"
    }
    assert result["decrypted"] == {"response": "Python 到浏览器"}
