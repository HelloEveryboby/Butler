import socket

from butler.core import doctor


def test_deepseek_guidance_contains_official_link_and_example(monkeypatch, capsys):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.setattr(
        doctor.config_loader,
        "get",
        lambda key, default=None: "deepseek" if key == "api.provider" else default,
    )

    suggestions = []
    doctor._check_provider_key(suggestions)

    output = capsys.readouterr().out
    assert "https://platform.deepseek.com/api_keys" in output
    assert "DEEPSEEK_API_KEY=sk-" in output
    assert "butler init" in suggestions[0]


def test_find_available_port_skips_occupied_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
        occupied.bind(("127.0.0.1", 0))
        port = occupied.getsockname()[1]
        alternative = doctor.find_available_port("127.0.0.1", port)

    assert alternative is not None
    assert alternative != port
    assert doctor._port_is_available("127.0.0.1", alternative)


def test_persist_port_preserves_existing_env(tmp_path):
    env_path = tmp_path / ".env"
    env_path.write_text("DEEPSEEK_API_KEY=keep-me\nBUTLER_API_PORT=5001\n", encoding="utf-8")

    doctor._persist_port(tmp_path, 5002)

    content = env_path.read_text(encoding="utf-8")
    assert "DEEPSEEK_API_KEY=keep-me" in content
    assert "BUTLER_API_PORT=5002" in content
    assert "BUTLER_API_PORT=5001" not in content


def test_doctor_cli_forwards_fix_and_port(monkeypatch):
    from butler import __main__ as entrypoint

    captured = {}
    monkeypatch.setattr(
        "butler.cli.doctor_cmd.run_doctor",
        lambda **kwargs: captured.update(kwargs),
    )

    entrypoint._launch_doctor(["--fix", "--host", "127.0.0.1", "--port", "5001"])

    assert captured == {"fix": True, "host": "127.0.0.1", "port": 5001}
