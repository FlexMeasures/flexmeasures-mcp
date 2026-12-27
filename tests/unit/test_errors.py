"""Mapping FlexMeasures failures to MCP-friendly results and errors."""

from __future__ import annotations

from types import SimpleNamespace

import aiohttp
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from flexmeasures_mcp.client import JobPending
from flexmeasures_mcp.errors import _describe_http_error, map_fm_errors


async def test_job_pending_becomes_structured_result():
    @map_fm_errors
    async def tool():
        raise JobPending("still busy", status="STARTED")

    result = await tool()

    assert result["pending"] is True
    assert result["status"] == "STARTED"
    assert "get_job_status" in result["hint"]


async def test_older_pending_schedule_error_becomes_structured_result():
    @map_fm_errors
    async def tool():
        raise ValueError("Scheduling job in progress. StorageScheduler was used.")

    result = await tool()

    assert result["pending"] is True
    assert result["status"] == "PENDING"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, "Authentication failed"),
        (403, "Forbidden"),
        (404, "Not found"),
        (422, "Validation failed"),
        (503, "Job queues unavailable"),
        (500, "FlexMeasures API error"),
    ],
)
def test_http_error_descriptions(status, expected):
    assert expected in _describe_http_error(status, "bad input")


async def test_client_response_error_becomes_tool_error():
    @map_fm_errors
    async def tool():
        raise aiohttp.ClientResponseError(
            request_info=None, history=(), status=404, message="missing"
        )

    with pytest.raises(ToolError, match="Not found"):
        await tool()


async def test_connection_error_becomes_tool_error():
    @map_fm_errors
    async def tool():
        raise ConnectionError("refused")

    with pytest.raises(ToolError, match="Cannot reach"):
        await tool()


@pytest.mark.parametrize(
    ("status", "expected"),
    [(403, r"Forbidden \(403\)"), (404, r"Not found \(404\)")],
)
async def test_http_error_wrapped_by_client_keeps_its_hint(status, expected):
    @map_fm_errors
    async def tool():
        raise ConnectionError("API error") from aiohttp.ClientResponseError(
            request_info=None, history=(), status=status, message="wrapped"
        )

    with pytest.raises(ToolError, match=expected):
        await tool()


async def test_content_type_error_wrapped_by_client_keeps_its_message():
    error = aiohttp.ContentTypeError(
        request_info=SimpleNamespace(real_url="http://test-host"),
        history=(),
        message="text/html",
    )

    @map_fm_errors
    async def unwrapped():
        raise error

    @map_fm_errors
    async def wrapped():
        raise ConnectionError("API error") from error

    with pytest.raises(ToolError, match="non-JSON") as expected:
        await unwrapped()
    with pytest.raises(ToolError) as actual:
        await wrapped()
    assert str(actual.value) == str(expected.value)


@pytest.mark.parametrize(
    "cause",
    [aiohttp.ClientConnectorError(None, OSError("refused")), TimeoutError()],
)
async def test_unreachable_server_wrapped_by_client_is_still_unreachable(cause):
    @map_fm_errors
    async def tool():
        raise ConnectionError("API error") from cause

    with pytest.raises(ToolError, match="Cannot reach"):
        await tool()


async def test_content_type_error_becomes_tool_error():
    @map_fm_errors
    async def tool():
        raise aiohttp.ContentTypeError(
            request_info=SimpleNamespace(real_url="http://test-host"),
            history=(),
            message="text/html",
        )

    with pytest.raises(ToolError, match="non-JSON"):
        await tool()


async def test_other_value_error_becomes_tool_error():
    @map_fm_errors
    async def tool():
        raise ValueError("invalid field")

    with pytest.raises(ToolError, match="invalid field"):
        await tool()
