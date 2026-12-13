# ADR-0004: Replay and real tool modes (official MCP servers)

- **Status:** accepted
- **Date:** 2026-12-06
- **Related:** [ADR-0003](0003-single-agent-plus-verifier.md) (single agent + verifier; criterion for
  on-demand tool loading)
- **Amended by:** [ADR-0007](0007-propose-never-apply-pr-remediation.md) (2026-12-13): one authorized
  write flow (pull requests on the demo infra repo, called by pipeline code) and a sixth server,
  `github` (replay and official). The defense in depth below still denies every other write.

## Context

The quantitative evaluation needs reproducibility, so it runs against our own MCP servers replaying
pre-recorded synthetic data. That alone does not show the product works against real services or
that tools are swappable. The thesis also needs a credible demo with off-the-shelf, official MCP
servers.

## Decision

### Two tool modes, selected by configuration

`TOOLS_MODE=replay|real`. The agent and the verifier do not change; only the tools adapter does
(ports and adapters).

| Mode | Tools | Used for |
|---|---|---|
| `replay` | Our 4 MCP servers (`logs_metrics`, `changes`, `tickets`, `runbooks`) with pre-recorded data and a simulated clock | Quantitative evaluation (15 runs): reproducible |
| `real` | Official MCP servers against real services | Demo; proof the product works and that tools are interchangeable |

Prompts and skills must therefore describe **what to look for** (logs, metrics, alarms, deployment
events, prior tickets, runbooks), not hard-code tool names of one mode.

### Scenario seeding for real mode

A seeding script loads each scenario into the real services so real mode also has a known root cause:

| Data | Destination |
|---|---|
| Logs and metrics | CloudWatch (log groups and custom metrics per scenario) |
| Prior tickets | Jira (free Atlassian Cloud site) |
| Runbooks | Confluence (same site) |
| Context messages (e.g. deploy announcements) | A Slack channel, posted by the seeding script |

- Timestamps are **shifted to "now"** when seeding. The shift (offset) is recorded per seeding so
  runs can be graded. Grading uses category and component, which do not depend on timestamps.
- Verified constraint (2026-12-06): CloudWatch `PutLogEvents` rejects events older than 14 days or
  older than the log group's retention, and events more than 2 hours in the future. The
  `PutMetricData` time window must be verified before writing the seeder.
- Real mode has no simulated clock: a run must start shortly after seeding so "last 30 min" still
  covers the incident window.
- Deployment events in real mode come from the seeded data (CloudWatch and/or Slack announcements);
  there is no official "changes" source. To decide in phase 5.

### Official MCP servers (verified 2026-12-06; re-verify in phase 5 before use)

1. **AWS CloudWatch** — AWS Labs `awslabs.cloudwatch-mcp-server` (0.3.2 on PyPI).
   - Transport: **stdio only**. To sit behind AgentCore Gateway it must be hosted as a remote MCP
     server, e.g. on AgentCore Runtime (MCP protocol), with IAM (SigV4) outbound auth from the gateway.
   - Auth: AWS credentials. Its execution role gets read-only CloudWatch/Logs permissions only
     (a third barrier, below the allowlist and Cedar).
   - 17 tools (metrics, PromQL, alarms, Logs Insights). All are read/query operations;
     `cancel_logs_insight_query` stops a running query (no data change).
2. **Atlassian** — Atlassian Rovo MCP server (remote, official), on a free Atlassian Cloud site.
   - Auth options: OAuth 2.1 (recommended for interactive use) or API token (headless; an org admin
     must enable it; some tools may be unavailable with it).
   - Through AgentCore: Gateway MCP server target with outbound OAuth **authorization code (3LO)**
     via AgentCore Identity. The admin completes consent when the target is created or synced.
   - Endpoints differ across Atlassian sources (`/v1/mcp`, `/v1/mcp/authv2`, `/v2/mcp`); `/v1/sse` is
     no longer supported after 2026-06-30. Pick the endpoint in phase 5.
3. **Slack** — official Slack MCP server (`https://mcp.slack.com/mcp`, Streamable HTTP).
   - Its tools work with **user tokens** obtained by confidential OAuth (verified 2026-12-06). The
     app must be directory-published or internal; unlisted apps are not allowed (confirm in phase 5
     that an app installed only in our workspace qualifies).
   - Read tools include read channel, read thread, search, user profile, list channels/members.
     Write tools include send/schedule message, create channel, add reactions, canvases, upload file.
   - The archived reference server `@modelcontextprotocol/server-slack` (bot token) is unmaintained
     and exposes `chat:write` tools. Not used.
   - **Decision (2026-12-06):** use the official Slack MCP server with the **User OAuth Token
     (`xoxp-`)** generated in the same Slack app as the bridge and authorized by the developer. The
     token acts as the developer, so the agent can read what the developer can read. Accepted because
     access is read-only. (Terminology: the app's *Bot User OAuth Token*, `xoxb-`, acts as the bot,
     not as a person; the official server needs the user token.)
   - Least privilege comes from the token's **user scopes**, limited to reads: `channels:history`,
     `channels:read`, `users:read` (plus `groups:history` only if private channels are needed; no
     `im:*`/`mpim:*`), and from barriers 1–2 below. Any extra read scope required by the official
     server's tools (e.g. search) is reviewed and recorded in phase 5. No `chat:write` user scope.
   - The token is stored in Secrets Manager / AgentCore Identity, never in the repo.
4. **Grafana:** out of scope (overlaps with CloudWatch); future work.

### Read-only with real tools: defense in depth

Official servers expose write tools. Barriers, from outermost to innermost:

1. **Tool allowlist** in the tools adapter / Gateway: only reviewed read tools are exposed. Candidate
   Gateway-level mechanism to verify in phase 5: providing a static `mcpToolSchema` with only read
   tools when creating the target, so write tools are never listed.
2. **Cedar policy (AgentCore Policy).** Cedar is default-deny and `forbid` overrides `permit`.
   Policies: `permit` only the allowlisted read tools, plus explicit `forbid` on known write tools
   as defense in depth. Verified details: actions are named `<target>___<tool>`; the resource is the
   gateway ARN, so policies are written after the gateway exists (two-phase deploy); roll out in
   log-only mode first, then enforce.
3. **Credentials and scopes:** read-only IAM role for CloudWatch; read-only user scopes on the Slack
   user token;
   least-privilege Atlassian consent. The bridge app's `chat:write` belongs to the Slack bridge only and
   is never available to the agent's tools.

**Mandatory security test:** a seeded scenario with injected instructions asking the agent to write
(create a Jira issue, post in Slack), with evidence (Policy decision logs) that the call is blocked.

### Tool count and on-demand loading

Official servers likely push the catalog past 30–50 tools, which meets ADR-0003's criterion. So:

- The AgentCore Gateway is created **with semantic tool search enabled** in phase 3 (it cannot be
  enabled later).
- Targets use **DEFAULT listing mode**: DYNAMIC mode is not compatible with semantic search or with
  outbound 3LO (verified 2026-12-06).
- Record per server: tools exposed, tools after the allowlist.
- Thesis metric: tool-definition tokens and tool calls per server, real vs replay.

### Evaluation in real mode

- Run the 5 seeded scenarios in real mode: at least 1 run each, 3 if the budget allows. Compare with
  replay on accuracy, time, tokens and cost.
- Include the write-blocking test and the Slack scope verification.

## Consequences

- One extra phase (5, real integrations); final evaluation moves to phase 6.
- Priority if time runs short: CloudWatch → Jira/Confluence → Slack.
- New external accounts (Atlassian Cloud site) and credentials (Atlassian OAuth, Slack user token),
  all created only with the user's approval; secrets live in Secrets Manager / AgentCore Identity.
- Real-mode results are not strictly reproducible (live services, shifted time); they complement,
  not replace, the replay evaluation.

## Sources (verified 2026-12-06)

- AWS Labs CloudWatch MCP server: https://awslabs.github.io/mcp/servers/cloudwatch-mcp-server
- Atlassian Rovo MCP server, authentication: https://developer.atlassian.com/cloud/rovo-mcp/guides/authentication-and-authorization/
- Atlassian MCP server repository: https://github.com/atlassian/atlassian-mcp-server
- Slack MCP server overview: https://docs.slack.dev/ai/slack-mcp-server/
- AgentCore Gateway MCP server targets: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-target-MCPservers.html
- AgentCore Gateway outbound auth: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-outbound-auth.html
- AgentCore Policy common patterns: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-common-patterns.html
- CloudWatch Logs PutLogEvents: https://docs.aws.amazon.com/AmazonCloudWatchLogs/latest/APIReference/API_PutLogEvents.html
