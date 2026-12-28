---
paths:
  - "src/agentic_sre/adapters/publishers/**"
  - "src/agentic_sre/entrypoints/**"
  - "infra/slack/**"
---

# Slack

## Bridge

- **Slack bridge:** AWS Lambda with a **Function URL (no API Gateway)** + Events API: verifies the
  Slack signature, ignores retries/duplicates, acks within 3 s, then (async self-invoke) invokes
  AgentCore Runtime via IAM with a session id derived from the thread (AgentCore session ids have a
  minimum length — derive e.g. `slack-<team>-<channel>-<thread_ts>`). **The Runtime posts to Slack**,
  not the Lambda (ADR-0005). Slack cannot call the Runtime directly (SigV4/JWT vs Slack HMAC).

## Step visibility ("thinking steps") and answer

- Slack text streaming: `chat.startStream` / `chat.appendStream` / `chat.stopStream`,
  `task_display_mode = "plan"`. The agent opens the plan (`plan_update` chunk). Tasks are per
  investigation phase / tool (e.g. "Querying logs_metrics", "Reading runbook", "Verifier"), each a
  `task_update` chunk: id, title, status `pending|in_progress|complete|error`, details = MCP tools
  called, output = short summary. The verifier is a task with verdict + reason. The stream is
  stopped there: it stays as the record of what was done.
- **The final answer is a second thread reply** (`chat.postMessage`, `markdown` block), so Slack
  notifies when the diagnosis is ready; an edited message notifies no one. Without a stream (e.g.
  alert runs with no `recipient_user_id`), the first message is `chat.postMessage` + `chat.update`.
- Published by a Slack adapter of the step-publisher port, driven by Strands hooks/callbacks. In the
  CLI the same port prints to the console.
- **Footer** (on the answer): Block Kit `context` block: models per role, total tokens
  (in/out/cache), estimated cost in USD prefixed with "≈", total time, verifier verdict. Tokens summed from Strands usage metrics across both roles;
  cost from a per-model price table in config. Same data goes to the per-run metrics record.
- Verified 2026-12-05 (docs.slack.dev): streams need `chat:write`; in channels `recipient_user_id`
  and `recipient_team_id` are required; max 10 min per stream; max 50 tasks/message; `details`/`output`
  ≤ 12,000 chars each. Re-verify block schemas (plan / task_card / context) before implementing.
- **Open (resolve in the Slack phase):** alert-triggered runs have no obvious `recipient_user_id`
  for channel streaming → configured on-call user, or fallback to `chat.postMessage` + `chat.update`.
