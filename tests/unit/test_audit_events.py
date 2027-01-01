"""Asset audit log contract and read-only MCP integration."""

from unittest.mock import AsyncMock

import json
import pytest

from flexmeasures_mcp.client import ExtendedFlexMeasuresClient


@pytest.fixture
async def audit_client(monkeypatch):
    client = ExtendedFlexMeasuresClient(
        email="test@seita.nl", password="secret", host="test-host",
        ssl=False, access_token="dummy-token",
    )
    request = AsyncMock()
    monkeypatch.setattr(client, "request", request)
    yield client, request
    await client.close()


def entry(user, event, timestamp):
    return {"active_user_name": user, "event": event, "event_datetime": timestamp}


async def test_audit_filters_and_pagination(audit_client):
    client, request = audit_client
    match = entry("Alice", "Updated flex-settings", "2026-12-31T10:00:00+01:00")
    request.return_value = ({
        "data": [
            match,
            entry("Bob", "Updated flex-settings", "2026-12-31T09:00:00Z"),
            entry("Alice", "Created asset", "2026-12-31T09:00:00Z"),
            entry("Alice", "Updated flex-settings", "2026-12-31T08:59:59Z"),
        ],
        "num-records": 9,
        "filtered-records": 9,
    }, 200)
    result = await client.get_audit_events(
        5, user="ALICE", event="FLEX", start="2026-12-31T09:00:00Z",
        end="2026-12-31T09:00:00Z", page=1, per_page=4,
    )
    assert result == {
        "data": [match], "page": 1, "per_page": 4, "total_records": 9,
        "matched_on_page": 1, "next_page": 2,
    }
    request.assert_awaited_once_with(
        uri="assets/5/auditlog", method="GET",
        params={"page": 1, "per_page": 4, "sort_by": "event_datetime", "sort_dir": "desc"},
    )


async def test_empty_filtered_page_still_has_next_page(audit_client):
    client, request = audit_client
    request.return_value = ({
        "data": [entry(None, "Created", "2026-12-31T09:00:00")],
        "num-records": 2, "filtered-records": 2,
    }, 200)
    result = await client.get_audit_events(5, user="Alice", per_page=1)
    assert result["data"] == []
    assert result["next_page"] == 2


async def test_legacy_utc_timestamp_and_last_page(audit_client):
    client, request = audit_client
    match = entry("Alice", "Updated", "2026-12-31T09:00:00")
    request.return_value = ({
        "data": [match], "num-records": 2, "filtered-records": 2,
    }, 200)
    result = await client.get_audit_events(
        5, start="2026-12-31T09:00:00Z", page=2, per_page=1,
    )
    assert result["data"] == [match]
    assert result["next_page"] is None


@pytest.mark.parametrize("kwargs", [
    {"asset_id": 0}, {"page": 0}, {"per_page": 101}, {"per_page": 0},
    {"start": "bad"}, {"start": "2026-12-31T09:00:00"},
    {"start": "2026-12-31T10:00:00Z", "end": "2026-12-31T09:00:00Z"},
])
async def test_invalid_filters_do_not_request(audit_client, kwargs):
    client, request = audit_client
    with pytest.raises(ValueError):
        await client.get_audit_events(**({"asset_id": 5} | kwargs))
    request.assert_not_awaited()


async def test_audit_http_failure(audit_client):
    client, request = audit_client
    request.return_value = ({"message": "Forbidden"}, 403)
    with pytest.raises(ValueError, match="403"):
        await client.get_audit_events(5)


async def test_read_only_mcp_audit_tool(make_session, mock_client):
    response = {
        "data": [], "page": 2, "per_page": 10, "total_records": 15,
        "matched_on_page": 0, "next_page": None,
    }
    mock_client.get_audit_events.return_value = response
    async with make_session(read_only=True) as session:
        result = await session.call_tool("get_audit_events", {
            "asset_id": 5, "user": "Alice", "event": "updated",
            "start": "2026-12-30T00:00:00Z", "page": 2, "per_page": 10,
        })
    assert not result.is_error
    assert json.loads(result.content[0].text) == response
    mock_client.get_audit_events.assert_awaited_once_with(
        asset_id=5, user="Alice", event="updated", start="2026-12-30T00:00:00Z",
        end=None, page=2, per_page=10,
    )
