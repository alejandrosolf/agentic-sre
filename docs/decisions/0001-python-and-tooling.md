# ADR-0001: Python 3.14, uv, ruff, pytest

- **Status:** accepted
- **Date:** 2026-12-05

## Context

The system runs in three places: locally (CLI), on Amazon Bedrock AgentCore Runtime (agents and
MCP servers), and on AWS Lambda (Slack bridge). One Python version must work in all three and with
the main libraries: Strands Agents, the AgentCore SDK and the MCP SDK.

## Verification (2026-12-05)

| Component | Python 3.14 | Source |
|---|---|---|
| AWS Lambda managed runtime | `python3.14`, GA since 2025-11 | AWS What's New, Lambda runtimes page |
| AgentCore Runtime (direct code deploy) | `PYTHON_3_14`, deprecation 2030-06-30 | AgentCore dev guide, "Supported language runtimes" |
| `strands-agents` 1.69.0 | classifier 3.14 | PyPI |
| `mcp` 2.3.0 | classifier 3.14 | PyPI |
| `bedrock-agentcore` 1.30.0 | `>=3.10`, no 3.14 classifier | PyPI |

Smoke test on CPython 3.14.10 (macOS arm64): `strands-agents`, `bedrock-agentcore`, `mcp`,
`pydantic`, `boto3` install and import correctly, including `ConcurrentToolExecutor`,
`AgentSkills`, `BedrockModel`, `MCPClient` and `BedrockAgentCoreApp`.

## Findings that affect the design

1. **MCP SDK 2.x renamed `FastMCP` to `MCPServer`** (`from mcp.server.mcpserver import MCPServer`),
   and other APIs changed. Use the v2 docs and migration guide; v1 examples online are outdated.
2. **`strands-agents` 1.69 requires `mcp>=1.23,<2.4`.** We pin `mcp>=2.3,<2.4`.
3. **The `bedrock-agentcore[strands-agents]` extra requires `mcp<2`**, which conflicts with (2).
   We install `bedrock-agentcore` without that extra (it is only a convenience bundle). The AgentCore
   Memory session manager for Strands must be re-verified against mcp 2.x in the cloud phase.

## Decision

- Python **3.14** (`.python-version`, `requires-python = ">=3.14,<3.15"`, ruff `target-version`).
- `uv` for dependencies, with the committed `uv.lock`; CI uses `uv sync --locked`.
- `ruff` for lint and format (includes bandit `S` rules); `pytest` with `pytest-asyncio`.
- Tests that call Bedrock are marked `bedrock` and excluded from default CI.
- `bedrock-agentcore` and `slack-sdk` are added when their phases start, not before.

## Consequences

- If a future library release drops 3.14 or the extra conflict blocks the cloud phase, fall back to
  3.13 (supported everywhere until 2029) and record it in a new ADR.
- `tests/unit/test_smoke.py` fails fast if any of the relied-on import paths change.

## Sources (consulted 2026-12-05)

- AWS Lambda adds support for Python 3.14: https://aws.amazon.com/about-aws/whats-new/2025/11/aws-lambda-python-314
- AgentCore Runtime, supported language runtimes and deprecation policy: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-code-deploy-supported-runtimes.html
- `strands-agents` on PyPI: https://pypi.org/project/strands-agents/
- `bedrock-agentcore` on PyPI: https://pypi.org/project/bedrock-agentcore/
- `mcp` (MCP Python SDK) on PyPI: https://pypi.org/project/mcp/
- MCP Python SDK v2 migration guide (`FastMCP` → `MCPServer`): https://py.sdk.modelcontextprotocol.io/v2/migration/#fastmcp-renamed-to-mcpserver
- Strands, tool executors (`ConcurrentToolExecutor`): https://strandsagents.com/docs/user-guide/concepts/tools/executors/
- Strands, AgentSkills plugin: https://strandsagents.com/docs/user-guide/concepts/plugins/skills/
- astral-sh/setup-uv releases (full version tags only): https://github.com/astral-sh/setup-uv/releases
