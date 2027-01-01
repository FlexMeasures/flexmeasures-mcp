"""Exercise the asset audit-log tool against the isolated FlexMeasures stack."""

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        os.environ.get("FLEXMEASURES_E2E_HOST") is None,
        reason="set FLEXMEASURES_E2E_HOST (+_EMAIL/_PASSWORD) to run e2e tests",
    ),
]


async def test_read_only_asset_audit_events(live_session):
    start = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    name = f"audit e2e {uuid.uuid4().hex[:8]}"
    async with live_session() as session:
        types = await session.call_tool("list_asset_types", {})
        assert not types.is_error, types.content
        asset_type = types.structured_content["result"][0]["id"]
        asset = await session.call_tool(
            "create_asset", {"name": name, "generic_asset_type_id": asset_type}
        )
        assert not asset.is_error, asset.content
        asset_id = asset.structured_content["id"]
        updated = await session.call_tool(
            "update_asset", {"asset_id": asset_id, "updates": {"name": name + " updated"}}
        )
        assert not updated.is_error, updated.content

    async with live_session(read_only=True) as session:
        audit = await session.call_tool(
            "get_audit_events", {"asset_id": asset_id, "start": start, "per_page": 1}
        )
        assert not audit.is_error, audit.content
        page = audit.structured_content
        assert page["total_records"] >= 2
        assert page["next_page"] == 2
        assert len(page["data"]) == 1
        record = page["data"][0]
        assert record["event"]
        assert record["active_user_name"]
        filtered = await session.call_tool("get_audit_events", {
            "asset_id": asset_id, "event": record["event"],
            "user": record["active_user_name"], "start": start,
        })
        assert not filtered.is_error, filtered.content
        assert record in filtered.structured_content["data"]
        missing = await session.call_tool(
            "get_audit_events", {"asset_id": asset_id, "event": str(uuid.uuid4())}
        )
        assert not missing.is_error, missing.content
        assert missing.structured_content["data"] == []
