# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Initial FlexMeasures MCP server supporting assets, sensors, time-series data, forecasting, scheduling, jobs, and automations (#1).
- Read-only mode (`FLEXMEASURES_MCP_READ_ONLY` / `--read-only`) to expose only inspection tools (#3).
- Plugin entry-point mechanism (`flexmeasures_mcp.tools`) for third-party tool extensions.
- Contributing guidelines with AI tool disclosure policy (`CONTRIBUTING.md`).
- Automated PyPI release pipeline with version consistency checks, GitHub Release notes, and Trusted Publishing.

### Changed

- Require Python 3.11+ to align with FlexMeasures core (#4).
- Ported to `mcp` 2.x and `flexmeasures-client` 0.10+ (#6).
- Resolve `flexmeasures_mcp.__version__` dynamically from installed package metadata.