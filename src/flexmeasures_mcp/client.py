"""The FlexMeasures API client the MCP tools use.

``flexmeasures-client`` 0.10 ships most of what this server needs - scheduling
and forecast triggers, job status that reports a 202 as ``QUEUED``/``STARTED``
instead of failing, automation CRUD - so this subclass keeps only the gaps:

* ``get_schedule`` and ``get_forecast`` answer "pending" instead of polling. The
  tools tell an agent to poll ``get_job_status`` itself, so a read never blocks
  on a worker.
* ``get_asset_jobs`` and ``get_health_ready``, which the client does not wrap.

Async job semantics: FlexMeasures answers 202 to a GET of a job that has not
finished (API v3.0-32 and later). The client polls such a response until its
attempt budget runs out; we pass it through instead and raise ``JobPending``,
which ``errors.py`` turns into a structured pending result for the agent.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pandas as pd
from flexmeasures_client import FlexMeasuresClient

#: statuses that signal an accepted (enqueued) asynchronous job
ACCEPTED_STATUSES = (200, 202)

#: the FlexMeasures server version from which a schedule accepts a unit parameter
SERVER_SIDE_UNIT_CONVERSION = "0.32.0"


class JobPending(Exception):
    """The asynchronous job exists but has not finished yet."""

    def __init__(self, message: str, status: str | None = None):
        super().__init__(message)
        self.status = status


@dataclass
class ExtendedFlexMeasuresClient(FlexMeasuresClient):
    """FlexMeasuresClient plus pending-aware reads and the MCP server's gaps."""

    def __post_init__(self, *init_vars):
        # flexmeasures-client 0.9.6+ passes its deprecated settings aliases
        # (max_polling_steps and friends) on positionally; hand them to the base
        # class. Then keep an MCP tool from blocking: one attempt per request and
        # no retry loop - an agent polls get_job_status itself.
        super().__post_init__(*init_vars)
        self.max_request_attempts = 1

    # -- reads of a job's result: answer pending, never poll

    async def get_schedule(
        self,
        sensor_id: int,
        schedule_id: str,
        duration: str | timedelta | None = None,
        unit: str | None = None,
    ) -> dict:
        """The schedule values, or JobPending while the worker is still on it.

        :param unit: desired unit for the values; converted by the server on
                     FlexMeasures 0.32.0 and later. On older servers the values
                     come in the sensor's own unit.
        """
        params: dict = {}
        if duration is not None:
            params["duration"] = pd.Timedelta(duration).isoformat()
        if unit is not None and await self.server_version_at_least(
            SERVER_SIDE_UNIT_CONVERSION
        ):
            params["unit"] = unit
        response, status = await self.request(
            uri=f"sensors/{sensor_id}/schedules/{schedule_id}",
            method="GET",
            params=params,
            pass_through_statuses=frozenset({202}),
        )
        self._raise_if_pending(status, response, "Scheduling")
        if status != 200:
            raise ValueError(f"Request failed with status code {status}: {response}")
        return response

    async def get_forecast(self, sensor_id: int, forecast_id: str) -> dict:
        """The forecast values, or JobPending while the worker is still on it."""
        response, status = await self.request(
            uri=f"sensors/{sensor_id}/forecasts/{forecast_id}",
            method="GET",
            pass_through_statuses=frozenset({202}),
        )
        self._raise_if_pending(status, response, "Forecasting")
        if status != 200:
            raise ValueError(f"Request failed with status code {status}: {response}")
        return response

    # -- forecasting (the client's trigger has a different surface; keep ours)

    async def trigger_forecast(
        self,
        sensor_id: int,
        start: str | datetime,
        duration: str | timedelta,
        model: str | None = None,
        config: dict | None = None,
        prior: str | datetime | None = None,
    ) -> dict:
        """Trigger a forecasting job; returns the response body (with the job UUID
        under both "forecast" and, on newer servers, "job_id")."""
        message: dict = {
            "start": pd.Timestamp(start).isoformat(),
            "duration": pd.Timedelta(duration).isoformat(),
        }
        if model is not None:
            message["model"] = model
        if config is not None:
            message["config"] = config
        if prior is not None:
            message["prior"] = pd.Timestamp(prior).isoformat()
        response, status = await self.request(
            uri=f"sensors/{sensor_id}/forecasts/trigger",
            json_payload=message,
        )
        self._check_accepted(status)
        if not isinstance(response, dict) or not isinstance(
            response.get("forecast"), str
        ):
            raise ValueError(f"Expected a forecast job ID, but got: {response}")
        return response

    # -- jobs of an asset (not in the client)

    async def get_asset_jobs(self, asset_id: int) -> dict:
        """List background jobs related to an asset."""
        response, status = await self.request(
            uri=f"assets/{asset_id}/jobs", method="GET"
        )
        if status != 200:
            raise ValueError(f"Request failed with status code {status}: {response}")
        return response

    # -- asset audit events (not in the client)

    async def get_audit_events(
        self,
        asset_id: int,
        user: str | None = None,
        event: str | None = None,
        start: str | None = None,
        end: str | None = None,
        page: int = 1,
        per_page: int = 50,
    ) -> dict:
        """Read one upstream audit-log page and apply precise local filters."""
        if asset_id < 1 or page < 1 or not 1 <= per_page <= 100:
            raise ValueError("asset_id and page must be positive; per_page must be 1-100")
        start_dt = self._audit_timestamp(start) if start is not None else None
        end_dt = self._audit_timestamp(end) if end is not None else None
        if start_dt and end_dt and start_dt > end_dt:
            raise ValueError("start must not be after end")

        response, status = await self.request(
            uri=f"assets/{asset_id}/auditlog",
            method="GET",
            params={
                "page": page,
                "per_page": per_page,
                "sort_by": "event_datetime",
                "sort_dir": "desc",
            },
        )
        if status != 200:
            raise ValueError(f"Request failed with status code {status}: {response}")

        matches = []
        for record in response["data"]:
            if user is not None and user.casefold() not in (
                record.get("active_user_name") or ""
            ).casefold():
                continue
            if event is not None and event.casefold() not in record["event"].casefold():
                continue
            if start_dt is not None or end_dt is not None:
                timestamp = self._audit_timestamp(
                    record["event_datetime"], allow_naive=True
                )
                if start_dt is not None and timestamp < start_dt:
                    continue
                if end_dt is not None and timestamp > end_dt:
                    continue
            matches.append(record)

        # Counts describe the upstream page, not all matching events. Even an
        # empty filtered page may be followed by matching events.
        total = response["num-records"]
        return {
            "data": matches,
            "page": page,
            "per_page": per_page,
            "total_records": total,
            "matched_on_page": len(matches),
            "next_page": page + 1 if page * per_page < total else None,
        }

    @staticmethod
    def _audit_timestamp(value: str, *, allow_naive: bool = False) -> datetime:
        """Parse an ISO datetime; older servers returned naive UTC timestamps."""
        try:
            timestamp = datetime.fromisoformat(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("audit timestamps must be ISO 8601 datetimes") from exc
        if timestamp.tzinfo is None:
            if not allow_naive:
                raise ValueError("start and end must include a timezone offset")
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        return timestamp

    # -- health

    async def get_health_ready(self) -> dict:
        response, _status = await self.request(
            uri="health/ready", method="GET", include_auth=False
        )
        return response

    # -- helpers

    @staticmethod
    def _raise_if_pending(status: int, response: object, what: str) -> None:
        """Turn a passed-through 202 into JobPending, with the server's own status."""
        if status != 202:
            return
        body = response if isinstance(response, dict) else {}
        raise JobPending(
            body.get("message", f"{what} job still in progress."),
            status=body.get("status"),
        )

    @staticmethod
    def _check_accepted(status: int) -> None:
        if status not in ACCEPTED_STATUSES:
            raise ValueError(f"Request failed with status code {status}")
