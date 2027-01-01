"""MCP server for FlexMeasures."""

from importlib.metadata import PackageNotFoundError, version

try:
    # Read from installed package metadata so pyproject.toml stays
    # the single source of truth for the Python package version.
    __version__ = version("flexmeasures-mcp")
except PackageNotFoundError:
    # Fallback when importing directly from an uninstalled source checkout.
    __version__ = "0.0.0+unknown"