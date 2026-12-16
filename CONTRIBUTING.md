# Contributing to flexmeasures-mcp

Thanks for your interest. Issues and pull requests are welcome; the roadmap lives in the milestone issues (filter `label:milestone`).

## AI policy

AI tools (code assistants, agents, generators) are welcome in this project, with three rules:

1. **You own what you submit.** You must understand every line and be able to explain and defend it in review.
2. **CI must be green.** You are responsible for the result, including passing tests and lint.
3. **Disclose your tools.** Mention which AI tools you used and how, in the PR description.

Undisclosed or unexplainable AI-generated code will be reverted.

## Development

See the Development section in the README. Run `uv run pytest` before opening a PR; e2e tests use `tests/e2e/docker-compose.yml`, never a shared instance.
