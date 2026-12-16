"""ExtendedFlexMeasuresClient: the pending-aware reads and the MCP server's gaps.

Everything else the tools use - scheduling and forecast triggers, job status,
automation CRUD - comes from flexmeasures-client 0.10 and is tested there. The
interesting part here is that a read of a job's result never polls: FlexMeasures
answers 202 while a worker is still busy, and that has to reach the agent as a
pending result rather than as a connection error.
"""

from __future__ import annotations

import pandas as pd
import pytest

from flexmeasures_mcp.client import ExtendedFlexMeasuresClient, JobPending

UUID = "b3d26a8a-7a43-4a9f-93e1-fc2a869ea97b"


@pytest.fixture
async def fm_client():
    client = ExtendedFlexMeasuresClient(
        email="test@seita.nl",
        password="secret",
        host="test-host",
        ssl=False,
        access_token="dummy-token",
    )
    yield client
    await client.close()


def fake_request(fm_client, monkeypatch, payload, status, calls: list | None = None):
    async def _request(**kwargs):
        if calls is not None:
            calls.append(kwargs)
        return payload, status

    monkeypatch.setattr(fm_client, "request", _request)


async def test_mcp_tools_never_poll(fm_client):
    """One attempt per request: an agent polls get_job_status itself."""
    assert fm_client.max_request_attempts == 1


async def test_get_schedule_passes_202_through_as_pending(fm_client, monkeypatch):
    calls: list = []
    fake_request(
        fm_client,
        monkeypatch,
        {"status": "QUEUED", "message": "Scheduling job waiting to be processed."},
        202,
        calls,
    )
    with pytest.raises(JobPending) as excinfo:
        await fm_client.get_schedule(sensor_id=10, schedule_id=UUID)

    assert excinfo.value.status == "QUEUED"
    assert "waiting to be processed" in str(excinfo.value)
    assert calls[0]["uri"] == f"sensors/10/schedules/{UUID}"
    # the 202 must not be polled by the client's retry loop
    assert calls[0]["pass_through_statuses"] == frozenset({202})


async def test_get_schedule_returns_values(fm_client, monkeypatch):
    calls: list = []
    payload = {
        "values": [-0.0, 500.0],
        "start": "2026-07-13T00:00:00+02:00",
        "duration": "PT2H",
        "unit": "kW",
    }
    fake_request(fm_client, monkeypatch, payload, 200, calls)
    response = await fm_client.get_schedule(
        sensor_id=10, schedule_id=UUID, duration="PT2H"
    )
    assert response["values"] == [-0.0, 500.0]
    # pandas normalizes the ISO duration (PT2H -> P0DT2H0M0S)
    assert calls[0]["params"]["duration"] == pd.Timedelta("PT2H").isoformat()


async def test_get_schedule_asks_the_server_for_a_unit_when_it_can(
    fm_client, monkeypatch
):
    calls: list = []
    fake_request(fm_client, monkeypatch, {"values": [], "unit": "MW"}, 200, calls)
    fm_client.server_version = "1.2.0"
    await fm_client.get_schedule(sensor_id=10, schedule_id=UUID, unit="MW")
    assert calls[0]["params"]["unit"] == "MW"


async def test_get_schedule_rejects_failed_status(fm_client, monkeypatch):
    fake_request(fm_client, monkeypatch, {"message": "gone"}, 404)
    with pytest.raises(ValueError, match="404"):
        await fm_client.get_schedule(sensor_id=10, schedule_id=UUID)


async def test_get_forecast_pending_raises_jobpending(fm_client, monkeypatch):
    calls: list = []
    fake_request(
        fm_client,
        monkeypatch,
        {"status": "STARTED", "message": "Forecasting job in progress."},
        202,
        calls,
    )
    with pytest.raises(JobPending) as excinfo:
        await fm_client.get_forecast(sensor_id=3, forecast_id=UUID)
    assert excinfo.value.status == "STARTED"
    assert calls[0]["pass_through_statuses"] == frozenset({202})


async def test_get_forecast_returns_values(fm_client, monkeypatch):
    fake_request(fm_client, monkeypatch, {"values": [1.0], "unit": "kW"}, 200)
    response = await fm_client.get_forecast(sensor_id=3, forecast_id=UUID)
    assert response["values"] == [1.0]


async def test_get_forecast_rejects_failed_status(fm_client, monkeypatch):
    fake_request(fm_client, monkeypatch, {"message": "missing"}, 404)
    with pytest.raises(ValueError, match="404"):
        await fm_client.get_forecast(sensor_id=3, forecast_id=UUID)


async def test_trigger_forecast_accepts_202(fm_client, monkeypatch):
    calls: list = []
    fake_request(
        fm_client,
        monkeypatch,
        {"forecast": UUID, "job_id": UUID, "status": "ACCEPTED"},
        202,
        calls,
    )
    response = await fm_client.trigger_forecast(
        sensor_id=3, start="2026-07-13T00:00:00+02:00", duration="P2D"
    )
    assert response["forecast"] == UUID
    assert calls[0]["uri"] == "sensors/3/forecasts/trigger"
    # pandas normalizes the ISO duration (P2D -> P2DT0H0M0S)
    assert calls[0]["json_payload"]["duration"].startswith("P2D")


async def test_trigger_forecast_rejects_bad_payload(fm_client, monkeypatch):
    fake_request(fm_client, monkeypatch, {"forecast": 123}, 202)
    with pytest.raises(ValueError, match="Expected a forecast job ID"):
        await fm_client.trigger_forecast(
            sensor_id=3, start="2026-07-13T00:00:00+02:00", duration="P2D"
        )


async def test_trigger_forecast_rejects_other_statuses(fm_client, monkeypatch):
    fake_request(fm_client, monkeypatch, {"message": "nope"}, 405)
    with pytest.raises(ValueError, match="405"):
        await fm_client.trigger_forecast(
            sensor_id=3, start="2026-07-13T00:00:00+02:00", duration="P2D"
        )


async def test_get_asset_jobs(fm_client, monkeypatch):
    calls: list = []
    fake_request(fm_client, monkeypatch, {"jobs": []}, 200, calls)
    response = await fm_client.get_asset_jobs(asset_id=5)
    assert response == {"jobs": []}
    assert calls[0]["uri"] == "assets/5/jobs"


async def test_get_health_ready(fm_client, monkeypatch):
    calls: list = []
    fake_request(fm_client, monkeypatch, {"database": "ok"}, 200, calls)
    response = await fm_client.get_health_ready()
    assert response == {"database": "ok"}
    assert calls[0]["uri"] == "health/ready"
    assert calls[0]["include_auth"] is False
