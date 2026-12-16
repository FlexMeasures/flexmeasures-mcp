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


def test_cli_read_only_flag_overrides_env_and_keeps_other_settings(monkeypatch):
    """--read-only wins over FLEXMEASURES_MCP_READ_ONLY=false, and building
    the settings for the flag must not drop the rest of the environment
    (host, gated toggles) on the floor."""
    fake = FakeServer()
    captured = {}

    def fake_create_server(settings=None):
        captured["settings"] = settings
        return fake

    monkeypatch.setattr(cli, "create_server", fake_create_server)
    monkeypatch.setenv("FLEXMEASURES_HOST", "company.flexmeasures.io")
    monkeypatch.setenv("FLEXMEASURES_MCP_READ_ONLY", "false")
    monkeypatch.setenv("FLEXMEASURES_MCP_ENABLE_DELETE", "true")
    monkeypatch.setattr("sys.argv", ["flexmeasures-mcp", "--read-only"])

    cli.main()

    settings = captured["settings"]
    assert settings.read_only is True
    assert settings.host == "company.flexmeasures.io"
    assert settings.enable_delete is True
    assert fake.runs == [{"transport": "stdio"}]
