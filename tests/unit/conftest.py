from __future__ import annotations

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest
from mcp import Client

from flexmeasures_mcp.client import ExtendedFlexMeasuresClient
from flexmeasures_mcp.config import Settings
from flexmeasures_mcp.server import create_server


@pytest.fixture
def mock_client():
    client = AsyncMock(spec=ExtendedFlexMeasuresClient)
    client.host = "test-host"
    return client


@pytest.fixture
def make_session(mock_client):
    """Yield an in-process MCP client talking to a server whose FlexMeasures
    client is mocked.

    mcp 2.x dropped ``mcp.shared.memory.create_connected_server_and_client_session``
    in favour of passing the server instance to ``mcp.Client`` directly. Legacy
    mode keeps the handshake-era result shapes these tests assert on.
    """

    @asynccontextmanager
    async def _make(**settings_kwargs):
        settings = Settings(
            host="test-host", email="test@seita.nl", password="secret", **settings_kwargs
        )
        server = create_server(settings=settings, client_factory=lambda _s: mock_client)
        async with Client(server, mode="legacy") as session:
            yield session

    return _make
