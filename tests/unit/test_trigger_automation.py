"""On-demand automation MCP tool contract and write gating."""

from uuid import UUID

import pytest

JOB_ID = "364bfd06-c1fa-430b-8d25-8f5a547651fb"


async def test_trigger_automation_returns_accepted_response(make_session, mock_client):
    payload = {
        "status": "ACCEPTED",
        "job": JOB_ID,
        "job-url": f"/api/v3_0/jobs/{JOB_ID}",
        "n-jobs": 2,
        "message": "Request has been accepted for processing.",
    }
    mock_client.trigger_automation.return_value = payload
    async with make_session() as session:
        result = await session.call_tool(
            "trigger_automation", {"asset_id": 5, "automation_id": 7}
        )
    assert not result.is_error
    assert result.structured_content == payload
    assert UUID(result.structured_content["job"])
    mock_client.trigger_automation.assert_awaited_once_with(
        asset_id=5, automation_id=7
    )
    mock_client.trigger_and_await_automation.assert_not_awaited()
    mock_client.update_automation.assert_not_awaited()


async def test_trigger_automation_is_unavailable_in_read_only_mode(
    make_session, mock_client
):
    async with make_session(read_only=True) as session:
        assert "trigger_automation" not in {
            tool.name for tool in (await session.list_tools()).tools
        }
        result = await session.call_tool(
            "trigger_automation", {"asset_id": 5, "automation_id": 7}
        )
    assert result.is_error
    mock_client.trigger_automation.assert_not_awaited()


@pytest.mark.parametrize("status", [404, 422])
async def test_trigger_automation_error_is_not_accepted(
    make_session, mock_client, status
):
    mock_client.trigger_automation.side_effect = ValueError(
        f"Request failed with status code {status}: automation cannot run"
    )
    async with make_session() as session:
        result = await session.call_tool(
            "trigger_automation", {"asset_id": 5, "automation_id": 7}
        )
    assert result.is_error
    assert str(status) in result.content[0].text


async def test_report_prompt_offers_on_demand_run(make_session):
    async with make_session() as session:
        prompt = await session.get_prompt(
            "setup_report_automation",
            {"asset_id": "5", "goal_description": "Daily energy"},
        )
    text = prompt.messages[0].content.text
    assert "trigger_automation(asset_id=5" in text
    assert "get_job_status" in text
    assert "If the user wants an immediate report" in text
