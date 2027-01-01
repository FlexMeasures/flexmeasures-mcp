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
from flexmeasures_mcp.config import Settings
from flexmeasures_mcp.server import TOKEN_ONLY_EMAIL, default_client_factory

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


def test_settings_loads_refresh_token(monkeypatch):
    monkeypatch.setenv("FLEXMEASURES_REFRESH_TOKEN", "rt-env-123")
    settings = Settings()
    assert settings.refresh_token == "rt-env-123"


async def test_default_client_factory_wires_refresh_token():
    settings = Settings(host="test-host", ssl=False, refresh_token="rt-initial")
    client = default_client_factory(settings)
    try:
        assert client.refresh_token == "rt-initial"
        assert client.access_token is None
        assert client.use_refresh_tokens is True
        assert client.email == TOKEN_ONLY_EMAIL
    finally:
        await client.close()


async def test_refresh_token_only_exchanges_and_rotates(monkeypatch):
    """A refresh token alone obtains an initial access token and rotates itself."""
    settings = Settings(host="test-host", ssl=False, refresh_token="rt-1")
    client = default_client_factory(settings)
    try:
        calls: list = []
        fake_request(
            client,
            monkeypatch,
            {"auth_token": "at-new", "refresh-token": "rt-2", "expires-in": 3600},
            200,
            calls,
        )
        token = await client.get_access_token()

        assert token == "at-new"
        assert client.access_token == "at-new"
        assert client.refresh_token == "rt-2"
        assert calls[0]["uri"] == "refreshAuthToken"
        assert calls[0]["json_payload"] == {"refresh-token": "rt-1"}
        assert calls[0]["include_auth"] is False
    finally:
        await client.close()


async def test_auto_refresh_on_401_retries_despite_single_attempt(monkeypatch):
    """On a 401, the client exchanges its refresh token and retries once."""

    class FakeResponse:
        def __init__(self, status: int, payload: dict):
            self.status = status
            self._payload = payload
            self.headers: dict[str, str] = {}

        async def json(self) -> dict:
            return self._payload

        def raise_for_status(self) -> None:
            raise AssertionError(f"Unexpected raise_for_status for HTTP {self.status}")

    settings = Settings(
        host="test-host",
        ssl=False,
        access_token="expired-at",
        refresh_token="rt-1",
    )
    client = default_client_factory(settings)
    recorded: list[tuple[str, str | None, dict | None]] = []

    async def fake_http(**kwargs):
        url = str(kwargs["url"])
        auth = (kwargs.get("headers") or {}).get("Authorization")
        payload = kwargs.get("json")
        recorded.append((url, auth, payload))

        if "refreshAuthToken" in url:
            return FakeResponse(
                200,
                {"auth_token": "fresh-at", "refresh-token": "rt-2", "expires-in": 3600},
            )
        if auth == "expired-at":
            return FakeResponse(401, {"message": "Token expired"})
        return FakeResponse(200, {"jobs": [{"id": "job-1"}]})

    try:
        monkeypatch.setattr(client.session, "request", fake_http)
        result = await client.get_asset_jobs(asset_id=5)

        assert result == {"jobs": [{"id": "job-1"}]}
        assert client.access_token == "fresh-at"
        assert client.refresh_token == "rt-2"
        assert len(recorded) == 3
        assert recorded[0][1] == "expired-at"
        assert "refreshAuthToken" in recorded[1][0]
        assert recorded[1][2] == {"refresh-token": "rt-1"}
        assert recorded[2][1] == "fresh-at"
    finally:
        await client.close()
