"""Run-now smoke test against a real FlexMeasures API (isolated stack only)."""

import os
import uuid

import pytest

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        os.environ.get("FLEXMEASURES_E2E_HOST") is None,
        reason="set FLEXMEASURES_E2E_HOST (+_EMAIL/_PASSWORD) to run e2e tests",
    ),
]


async def test_trigger_inactive_report_automation(live_session):
    """An inactive reporting automation can enqueue a job without activation."""
    async with live_session() as session:
        async def call(tool, args):
            result = await session.call_tool(tool, args)
            assert not result.is_error, (tool, result.content)
            return result.structured_content

        types = (await call("list_asset_types", {}))["result"]
        asset = await call("create_asset", {
            "name": f"report run-now {uuid.uuid4().hex[:8]}",
            "generic_asset_type_id": types[0]["id"],
        })
        asset_id = asset["id"]

        async def sensor(name):
            return (await call("create_sensor", {
                "name": name, "generic_asset_id": asset_id,
                "unit": "kW", "event_resolution": "PT1H",
            }))["id"]

        source = await sensor("input")
        output = await sensor("report output")
        automation = await call("create_automation", {
            "asset_id": asset_id,
            "name": "One-off report",
            "type": "reporting",
            "cronstr": "0 * * * *",
            "active": False,
            "generator": "PandasReporter",
            "config": {
                "required_input": [{"name": "flow"}],
                "required_output": [{"name": "copied_flow"}],
                "transformations": [{
                    "df_input": "flow", "df_output": "copied_flow",
                    "method": "copy",
                }],
            },
            "parameters": {
                "input": [{"name": "flow", "sensor": source}],
                "output": [{"name": "copied_flow", "sensor": output}],
            },
        })
        args = {"asset_id": asset_id, "automation_id": automation["id"]}
        before = await call("get_automation", args)
        assert before["active"] is False
        triggered = await call("trigger_automation", args)
        assert triggered["status"] == "ACCEPTED"
        assert uuid.UUID(triggered["job"])
        assert triggered["n-jobs"] >= 1
        after = await call("get_automation", args)
        assert after["active"] is False
        assert after["cron"] == before["cron"]
        # This checks enqueueing, not completed report output. The default
        # E2E compose worker does not listen on the reporting queue.
