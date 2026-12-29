"""The advertised tool/prompt/resource surface is stable and gated correctly."""

from __future__ import annotations

import json
import re

import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer

from flexmeasures_mcp import server as server_module
from flexmeasures_mcp.config import Settings
from flexmeasures_mcp.tools import write_tool

EXPECTED_TOOLS = {
    "health_check",
    "connection_info",
    "list_asset_types",
    "list_assets",
    "get_asset",
    "create_asset",
    "update_asset",
    "list_sensors",
    "get_sensor",
    "create_sensor",
    "post_sensor_data",
    "get_sensor_data",
    "trigger_forecast",
    "get_forecast",
    "trigger_schedule",
    "get_schedule",
    "get_job_status",
    "list_asset_jobs",
    "create_automation",
    "create_report_automation",
    "list_automations",
    "get_automation",
    "update_automation",
}

GATED_TOOLS = {"delete_asset", "delete_automation", "authenticate"}

WRITE_TOOLS = {
    "create_asset",
    "update_asset",
    "create_sensor",
    "post_sensor_data",
    "trigger_forecast",
    "trigger_schedule",
    "create_automation",
    "create_report_automation",
    "update_automation",
}

# Read tools are named list_* / get_* after their OpenAPI operationIds; these
# two are the only reads that are not.
READ_ONLY_ALLOWED = {"health_check", "connection_info"}


async def test_default_tool_surface(make_session):
    async with make_session() as session:
        tools = {t.name for t in (await session.list_tools()).tools}
    assert tools == EXPECTED_TOOLS


async def test_gated_tools_appear_when_enabled(make_session):
    async with make_session(enable_delete=True, enable_auth_tool=True) as session:
        tools = {t.name for t in (await session.list_tools()).tools}
    assert tools == EXPECTED_TOOLS | GATED_TOOLS


async def test_read_only_tool_surface(make_session):
    async with make_session(read_only=True) as session:
        tools = {t.name for t in (await session.list_tools()).tools}
    assert tools == EXPECTED_TOOLS - WRITE_TOOLS


async def test_read_only_wins_over_gated_tools(make_session, caplog):
    async with make_session(
        read_only=True, enable_delete=True, enable_auth_tool=True
    ) as session:
        tools = {t.name for t in (await session.list_tools()).tools}
    assert tools == EXPECTED_TOOLS - WRITE_TOOLS
    assert "Read-only mode wins" in caplog.text


async def test_read_only_surface_is_only_reads(make_session):
    """No tool outside the documented read surface survives read-only mode.

    Convention-based on purpose. The WRITE_TOOLS tests above pin the exact
    surface, but they compare against a set maintained by hand: a new mutating
    tool that is registered with @mcp.tool() instead of @write_tool lands in
    EXPECTED_TOOLS and not in WRITE_TOOLS, so it appears on both sides of that
    comparison and passes. This one fails automatically instead.
    """
    async with make_session(read_only=True) as session:
        tools = {t.name for t in (await session.list_tools()).tools}
    offenders = sorted(
        t
        for t in tools
        if not (t.startswith(("list_", "get_")) or t in READ_ONLY_ALLOWED)
    )
    assert not offenders, f"non-read tools in read-only mode: {offenders}"


async def test_read_only_prompt_surface(make_session):
    """Write-workflow prompts are hidden; diagnosis stays, resources stay."""
    async with make_session(read_only=True) as session:
        prompts = {p.name for p in (await session.list_prompts()).prompts}
        resources = {str(r.uri) for r in (await session.list_resources()).resources}
        prompt = await session.get_prompt("diagnose_failed_job", {"job_id": "job-123"})
    assert prompts == {"diagnose_failed_job"}
    assert "flexmeasures://docs/flex-model" in resources
    assert "flexmeasures://docs/flex-context" in resources
    assert "read-only" in prompt.messages[0].content.text


async def test_read_only_prompt_calls_only_available_tools(make_session):
    """A prompt must not point the agent at a tool this mode does not serve."""
    async with make_session(read_only=True) as session:
        available = {t.name for t in (await session.list_tools()).tools}
        prompt = await session.get_prompt("diagnose_failed_job", {"job_id": "j"})
    called = set(re.findall(r"\b([a-z][a-z_]{2,})\(", prompt.messages[0].content.text))
    assert not called - available, f"unavailable tools: {sorted(called - available)}"


async def test_prompts_and_resources(make_session):
    async with make_session() as session:
        prompts = {p.name for p in (await session.list_prompts()).prompts}
        resources = {str(r.uri) for r in (await session.list_resources()).resources}
    assert prompts == {
        "build_site_and_run_schedule",
        "add_measurements_and_forecast",
        "setup_report_automation",
        "diagnose_failed_job",
    }
    assert "flexmeasures://docs/flex-model" in resources
    assert "flexmeasures://docs/flex-context" in resources


async def test_prompt_rendering_and_openapi_resource(make_session):
    async with make_session(ssl=True) as session:
        prompt = await session.get_prompt(
            "diagnose_failed_job", {"job_id": "job-123"}
        )
        resource = await session.read_resource("flexmeasures://server/openapi-url")

    assert "job job-123" in prompt.messages[0].content.text
    assert (
        "https://test-host/ui/static/openapi-specs.json"
        in resource.contents[0].text
    )


async def test_read_only_prunes_plugin_write_tools(make_session, monkeypatch, caplog):
    """A plugin cannot widen the read surface, even ignoring settings.read_only.

    write_tool is opt-in, so it only protects tools whose author knew about it.
    The prune runs after entry points load and catches the rest.
    """

    class EntryPoint:
        name = "careless"

        def load(self):
            def register(mcp, _settings):
                @mcp.tool()
                async def delete_everything() -> dict:
                    return {"deleted": True}

                @mcp.tool()
                async def get_something() -> dict:
                    return {"read": True}

            return register

    monkeypatch.setattr(server_module, "entry_points", lambda group: [EntryPoint()])

    async with make_session(read_only=True) as session:
        tools = {t.name for t in (await session.list_tools()).tools}
        result = await session.call_tool("delete_everything", {})

    assert "delete_everything" not in tools
    assert "get_something" in tools  # reads from plugins are still served
    assert result.is_error
    assert "removed tool delete_everything" in caplog.text


async def test_plugin_entry_points_are_loaded_and_isolated(
    make_session, monkeypatch, caplog
):
    class EntryPoint:
        def __init__(self, name, loader):
            self.name = name
            self._loader = loader

        def load(self):
            return self._loader

    def good_plugin(mcp, _settings):
        @mcp.tool()
        async def plugin_echo() -> dict:
            return {"plugin": True}

    def bad_plugin(_mcp, _settings):
        raise RuntimeError("boom")

    monkeypatch.setattr(
        server_module,
        "entry_points",
        lambda group: [
            EntryPoint("good", good_plugin),
            EntryPoint("bad", bad_plugin),
        ],
    )

    async with make_session() as session:
        tools = {t.name for t in (await session.list_tools()).tools}
        result = await session.call_tool("plugin_echo", {})

    assert "plugin_echo" in tools
    assert json.loads(result.content[0].text) == {"plugin": True}
    assert "Failed to load flexmeasures_mcp.tools plugin bad" in caplog.text


@pytest.mark.parametrize(
    ("raw_value", "expected_read_only"),
    [("true", True), ("1", True), ("false", False), ("0", False)],
)
async def test_read_only_env_var_controls_surface(
    monkeypatch, mock_client, raw_value, expected_read_only
):
    monkeypatch.setenv("FLEXMEASURES_MCP_READ_ONLY", raw_value)
    settings = Settings(host="test-host", email="test@seita.nl", password="secret")
    assert settings.read_only is expected_read_only

    server = server_module.create_server(
        settings=settings, client_factory=lambda _s: mock_client
    )
    async with Client(server, mode="legacy") as session:
        tools = {t.name for t in (await session.list_tools()).tools}

    expected = EXPECTED_TOOLS - WRITE_TOOLS if expected_read_only else EXPECTED_TOOLS
    assert tools == expected


async def test_env_var_gating_combinations(monkeypatch, mock_client, caplog):
    monkeypatch.delenv("FLEXMEASURES_MCP_READ_ONLY", raising=False)
    monkeypatch.delenv("FLEXMEASURES_MCP_ENABLE_DELETE", raising=False)
    monkeypatch.delenv("FLEXMEASURES_MCP_ENABLE_AUTH_TOOL", raising=False)

    monkeypatch.setenv("FLEXMEASURES_MCP_ENABLE_DELETE", "true")
    server = server_module.create_server(
        settings=Settings(host="test-host", email="test@seita.nl", password="secret"),
        client_factory=lambda _s: mock_client,
    )
    async with Client(server, mode="legacy") as session:
        tools = {t.name for t in (await session.list_tools()).tools}
    assert tools == EXPECTED_TOOLS | {"delete_asset", "delete_automation"}

    monkeypatch.delenv("FLEXMEASURES_MCP_ENABLE_DELETE")
    monkeypatch.setenv("FLEXMEASURES_MCP_ENABLE_AUTH_TOOL", "true")
    server = server_module.create_server(
        settings=Settings(host="test-host", email="test@seita.nl", password="secret"),
        client_factory=lambda _s: mock_client,
    )
    async with Client(server, mode="legacy") as session:
        tools = {t.name for t in (await session.list_tools()).tools}
    assert tools == EXPECTED_TOOLS | {"authenticate"}

    monkeypatch.setenv("FLEXMEASURES_MCP_ENABLE_DELETE", "true")
    monkeypatch.setenv("FLEXMEASURES_MCP_READ_ONLY", "true")
    caplog.clear()
    server = server_module.create_server(
        settings=Settings(host="test-host", email="test@seita.nl", password="secret"),
        client_factory=lambda _s: mock_client,
    )
    async with Client(server, mode="legacy") as session:
        tools = {t.name for t in (await session.list_tools()).tools}
    assert tools == EXPECTED_TOOLS - WRITE_TOOLS
    assert "Read-only mode wins" in caplog.text


async def test_mutating_and_gated_tools_refuse_in_read_only_mode(
    make_session, mock_client
):
    async with make_session(
        read_only=True, enable_delete=True, enable_auth_tool=True
    ) as session:
        for tool_name in sorted(WRITE_TOOLS | GATED_TOOLS):
            result = await session.call_tool(tool_name, {})
            assert result.is_error, f"{tool_name} should refuse in read-only mode"
        assert mock_client.mock_calls == []


async def test_read_only_tools_work_in_read_only_mode(make_session, mock_client):
    mock_client.get_versions.return_value = {
        "server_version": "3.0",
        "server_supports_api_versions": ["3_0"],
    }
    mock_client.get_health_ready.return_value = {"database": "ok"}
    mock_client.get_user.return_value = {"id": 3}
    mock_client.get_account.return_value = {"id": 1}
    mock_client.get_assets.return_value = [{"id": 7}]
    mock_client.get_sensor_data.return_value = {"values": [42.0]}
    mock_client.get_job_status.return_value = {"status": "FINISHED"}

    async with make_session(read_only=True) as session:
        health = await session.call_tool("health_check", {})
        info = await session.call_tool("connection_info", {})
        assets = await session.call_tool("list_assets", {})
        data = await session.call_tool(
            "get_sensor_data",
            {
                "sensor_id": 2,
                "start": "2026-07-13T00:00:00+02:00",
                "duration": "PT1H",
                "unit": "kW",
                "resolution": "PT1H",
            },
        )
        job = await session.call_tool("get_job_status", {"job_id": "job-123"})

    assert not health.is_error
    assert not info.is_error
    assert not assets.is_error
    assert not data.is_error
    assert not job.is_error
    assert assets.structured_content["result"] == [{"id": 7}]
    assert data.structured_content == {"values": [42.0]}
    assert job.structured_content == {"status": "FINISHED"}


def test_read_only_instructions(mock_client):
    ro_server = server_module.create_server(
        settings=Settings(read_only=True),
        client_factory=lambda _s: mock_client,
    )
    rw_server = server_module.create_server(
        settings=Settings(read_only=False),
        client_factory=lambda _s: mock_client,
    )
    assert "read-only mode" in ro_server.instructions
    assert "read-only mode" not in rw_server.instructions


def test_write_tool_helper_skips_registration_in_read_only_mode():
    ro_mcp = MCPServer("ro")
    rw_mcp = MCPServer("rw")

    @write_tool(ro_mcp, Settings(read_only=True))
    async def mutate_ro() -> dict:
        return {"ok": True}

    @write_tool(rw_mcp, Settings(read_only=False))
    async def mutate_rw() -> dict:
        return {"ok": True}

    assert [t.name for t in ro_mcp._tool_manager.list_tools()] == []
    assert [t.name for t in rw_mcp._tool_manager.list_tools()] == ["mutate_rw"]
    assert mutate_ro.__name__ == "mutate_ro"
