"""Environment-variable parsing for the MCP gating toggles.

The tool-surface tests construct Settings directly, so they never exercise
the path a real deployment takes: FLEXMEASURES_MCP_READ_ONLY (and the gated
toggles it must win over) arriving as strings from the environment.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from flexmeasures_mcp.config import Settings

TOGGLES = (
    "FLEXMEASURES_MCP_READ_ONLY",
    "FLEXMEASURES_MCP_ENABLE_DELETE",
    "FLEXMEASURES_MCP_ENABLE_AUTH_TOOL",
)


@pytest.fixture(autouse=True)
def clean_toggle_env(monkeypatch):
    for name in TOGGLES:
        monkeypatch.delenv(name, raising=False)


def test_read_only_defaults_off():
    settings = Settings()
    assert settings.read_only is False
    assert settings.enable_delete is False
    assert settings.enable_auth_tool is False


@pytest.mark.parametrize("value", ["true", "True", "TRUE", "1", "yes", "on"])
def test_read_only_env_true_values(monkeypatch, value):
    monkeypatch.setenv("FLEXMEASURES_MCP_READ_ONLY", value)
    assert Settings().read_only is True


@pytest.mark.parametrize("value", ["false", "False", "FALSE", "0", "no", "off"])
def test_read_only_env_false_values(monkeypatch, value):
    monkeypatch.setenv("FLEXMEASURES_MCP_READ_ONLY", value)
    assert Settings().read_only is False


def test_read_only_env_invalid_value_is_rejected(monkeypatch):
    """A typo must fail loudly at startup, not silently serve write tools."""
    monkeypatch.setenv("FLEXMEASURES_MCP_READ_ONLY", "sometimes")
    with pytest.raises(ValidationError):
        Settings()


def test_gated_toggles_parse_from_env(monkeypatch):
    monkeypatch.setenv("FLEXMEASURES_MCP_ENABLE_DELETE", "true")
    monkeypatch.setenv("FLEXMEASURES_MCP_ENABLE_AUTH_TOOL", "true")
    settings = Settings()
    assert settings.enable_delete is True
    assert settings.enable_auth_tool is True
    assert settings.read_only is False


def test_read_only_env_does_not_enable_gated_toggles(monkeypatch):
    monkeypatch.setenv("FLEXMEASURES_MCP_READ_ONLY", "true")
    settings = Settings()
    assert settings.read_only is True
    assert settings.enable_delete is False
    assert settings.enable_auth_tool is False


def test_explicit_read_only_overrides_env(monkeypatch):
    """The --read-only flag builds Settings(read_only=True); that explicit
    value must win over a false in the environment."""
    monkeypatch.setenv("FLEXMEASURES_MCP_READ_ONLY", "false")
    assert Settings(read_only=True).read_only is True
