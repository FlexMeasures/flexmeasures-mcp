"""Command-line entry point behavior."""

from __future__ import annotations

from types import SimpleNamespace

from flexmeasures_mcp import cli


class FakeServer:
    def __init__(self):
        self.runs = []

    def run(self, **kwargs):
        self.runs.append(kwargs)


def test_cli_defaults_to_stdio(monkeypatch):
    fake = FakeServer()
    monkeypatch.setattr(cli, "create_server", lambda: fake)
    monkeypatch.setattr("sys.argv", ["flexmeasures-mcp"])

    cli.main()

    assert fake.runs == [{"transport": "stdio"}]


def test_cli_read_only_flag(monkeypatch):
    fake = FakeServer()
    captured = {}

    def fake_create_server(settings=None):
        captured["settings"] = settings
        return fake

    monkeypatch.setattr(cli, "create_server", fake_create_server)
    monkeypatch.setattr("sys.argv", ["flexmeasures-mcp", "--read-only"])

    cli.main()

    assert captured["settings"].read_only is True
    assert fake.runs == [{"transport": "stdio"}]


def test_cli_configures_streamable_http(monkeypatch):
    fake = FakeServer()
    monkeypatch.setattr(cli, "create_server", lambda: fake)
    monkeypatch.setattr(
        "sys.argv",
        [
            "flexmeasures-mcp",
            "--transport",
            "streamable-http",
            "--host",
            "0.0.0.0",
            "--port",
            "9000",
        ],
    )

    cli.main()

    # mcp 2.x takes the transport's bind options on run(), not on the server settings
    assert fake.runs == [{"transport": "streamable-http", "host": "0.0.0.0", "port": 9000}]


def test_cli_respects_read_only_env_var(monkeypatch):
    fake = FakeServer()
    seen = {}

    def fake_create_server(settings=None):
        seen["settings"] = settings
        return fake

    monkeypatch.setenv("FLEXMEASURES_MCP_READ_ONLY", "true")
    monkeypatch.setattr(cli, "create_server", fake_create_server)
    monkeypatch.setattr("sys.argv", ["flexmeasures-mcp"])

    cli.main()

    assert seen["settings"] is None
    assert cli.Settings().read_only is True
    assert fake.runs == [{"transport": "stdio"}]


def test_cli_read_only_flag_preserves_env_gating_flags(monkeypatch):
    fake = FakeServer()
    captured = {}

    def fake_create_server(settings=None):
        captured["settings"] = settings
        return fake

    monkeypatch.setenv("FLEXMEASURES_MCP_ENABLE_DELETE", "true")
    monkeypatch.setenv("FLEXMEASURES_MCP_ENABLE_AUTH_TOOL", "true")
    monkeypatch.setattr(cli, "create_server", fake_create_server)
    monkeypatch.setattr("sys.argv", ["flexmeasures-mcp", "--read-only"])

    cli.main()

    settings = captured["settings"]
    assert settings.read_only is True
    assert settings.enable_delete is True
    assert settings.enable_auth_tool is True
    assert fake.runs == [{"transport": "stdio"}]


def test_cli_read_only_with_streamable_http(monkeypatch):
    fake = FakeServer()
    captured = {}

    def fake_create_server(settings=None):
        captured["settings"] = settings
        return fake

    monkeypatch.setattr(cli, "create_server", fake_create_server)
    monkeypatch.setattr(
        "sys.argv",
        ["flexmeasures-mcp", "--read-only", "--transport", "streamable-http", "--port", "9001"],
    )

    cli.main()

    assert captured["settings"].read_only is True
    assert fake.runs == [{"transport": "streamable-http", "host": "127.0.0.1", "port": 9001}]
