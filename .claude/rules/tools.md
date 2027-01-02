---
paths:
  - "src/agentic_sre/mcp_servers/**"
  - "src/agentic_sre/adapters/tools/**"
  - "scenarios/**"
  - "tests/mcp/**"
  - "tests/security/**"
  - "pyproject.toml"
---

# Tools and MCP servers

- **Tool modes (ADR-0004):** `TOOLS_MODE=replay|real`; agent and verifier unchanged. Prompts and skills
  describe what to look for, never tool names of one mode.
  - **replay** (quantitative evaluation): own MCP servers (Python, MCP SDK) `logs_metrics`, `changes`,
    `tickets`, `runbooks`, serving pre-recorded data per scenario so runs are reproducible while the
    agent still reasons and really calls tools. Read-only by construction; Cedar enforces it again.
    Plus `github` (ADR-0007): serves a snapshot of the demo infra repo and *records* the PR flow
    (branch, files, PR) without touching GitHub.
  - **real** (demo, interchangeability): official MCP servers — AWS Labs CloudWatch (stdio → hosted on
    Runtime behind Gateway), Atlassian Rovo (Jira + Confluence, OAuth 3LO via AgentCore Identity),
    Slack (official server with the app's User OAuth Token `xoxp-`, read-only user scopes). A seeding script loads
    each scenario into CloudWatch, Jira, Confluence and Slack with timestamps shifted to "now"
    (offset recorded for grading).
  - **Read-only with real tools, defense in depth:** read-tool allowlist (adapter/Gateway) + Cedar
    (`permit` allowlisted reads, `forbid` known writes; default-deny) + read-only credentials and
    scopes. The bridge app's `chat:write` is never reachable from the agent's tools.
  - **The one write flow: PRs on the demo infra repo (ADR-0007).** GitHub's official MCP server
    (`github/github-mcp-server`). Reads for the agent. `create_branch`, `push_files`,
    `create_pull_request` for the pipeline only, permitted by Cedar only with `repo ==
    agentic-sre-demo-infra` and branch `like "agent/*"`. Merge, issues, labels, workflows and
    settings tools are never exposed. GitHub App with `contents` + `pull_requests` write only (no
    `workflows`), installed on that repo only, key in SSM SecureString. A `main` ruleset (code-owner
    review by the user, no bypass, no direct push, auto-merge off) is what blocks a merge. CI on
    `agent/*` has no secrets (the demo repo stores none). A workflow adds the `ai-generated` label.
    Each PR links the Slack thread and summarizes evidence and the verifier's verdict.
- **Simulated clock:** each scenario defines its incident time; tools resolve relative ranges
  ("last 30 min") against that time, never wall-clock time.
- **Replay format (ADR-0004):** `scenarios/sNN_<name>/` has `scenario.yaml` (id, split, incident
  time, alert), `expected.yaml` (the answer) and `data/`. MCP servers receive only `incident_time`
  and `data/`, and never open `expected.yaml`. A missing data file is an empty source; records later
  than `incident_time` are rejected.
- **Realistic results:** noisy logs, filtered and size-capped output that says when it was cut,
  tickets and runbooks with Jira- and Confluence-like fields.
- **No RAG:** plain filters and word search in `tickets` and `runbooks`; no embeddings, no vector
  store. (The Gateway's semantic tool search is a different thing and stays.)

## Verified facts

- **MCP SDK 2.x:** `FastMCP` was renamed to `MCPServer` (`mcp.server.mcpserver`). Use v2 docs only.
  Pin `mcp>=2.3,<2.4` (strands requires `<2.4`). Do NOT install `bedrock-agentcore[strands-agents]`
  (it requires `mcp<2`); install `bedrock-agentcore` without extras.
