---
paths:
  - "src/agentic_sre/core/**"
  - "src/agentic_sre/adapters/models/**"
  - "src/agentic_sre/adapters/memory/**"
  - "src/agentic_sre/entrypoints/**"
  - "skills/**"
---

# Agent, verifier and model

## Roles and control flow

- **Agent** (named `agent`; no orchestrator, no workers): classifies the request, investigates with
  all MCP tools and skills, reasons, and writes the answer. For a root-cause diagnosis it returns a
  structured `Diagnosis` with evidence references (tool, query, snippet) and, when a safe fix exists,
  an optional `recommended_fix`. All of the PR's content comes from the model: `diff` (against the
  demo infra repo), `title` and `commit_message` (Conventional Commits, what and why), `rationale`
  (why it fixes the root cause, risk, how to verify) and `branch_slug`.
  - `full_diagnosis`: alert or "why did this happen?" → form hypotheses, investigate, diagnose.
  - `point_question`: "what was deployed today?" → answer directly with only the tools needed.
  - `follow_up`: question in a thread with a prior investigation → reuse session memory;
    investigate only what is missing.
  - `open_pr`: "@agent open the PR" in a thread whose diagnosis the verifier approved → the pipeline
    (code, not the model) checks the conditions and opens the PR with exactly the approved
    `recommended_fix`. Code builds the branch name `agent/<incident-id>-<branch_slug>` and appends
    the Slack thread link, evidence summary, verifier verdict and incident id to the description.
- **Verifier** (the judge; no tools, ADR-0008) receives ONLY the diagnosis + cited evidence (never
  the agent's reasoning, to avoid self-approval), after the citation check passed. Its prompt asks it to actively look for why the root cause could be wrong.
  Checks: evidence supports root cause; no unsafe actions proposed; signs of injected instructions;
  the `recommended_fix`, if any, addresses the root cause, is minimal and touches nothing sensitive,
  and its title, commit message and rationale describe the change accurately.
  (Schema validity and citations are already enforced by code, and so is that a root cause cites at
  least one log, metric, trace or change of this incident, not only a ticket or runbook.) It never
  edits the diagnosis: it approves or rejects. A rejection lists **concrete revision requests** (what to check, where, why),
  which the agent runs in the next round. In rounds 2–3 it sees the new diagnosis and its own
  previous requests as a checklist, never its previous verdict or reasoning (avoids drift toward
  leniency).
- **Verify, never assume.** If evidence stays insufficient after the last round, the answer sets
  `inconclusive` and is shown as an unconfirmed hypothesis: most likely cause, supporting evidence,
  what is missing to confirm it, suggested next check.
- **Verifier toggle:** `VERIFIER_ENABLED=true|false`, a development switch only. The verifier's
  value is measured by grading the round-1 diagnosis in the same runs (ADR-0010), so the agent's
  prompt and round-1 behaviour must not depend on this switch.
- **Control flow is deterministic code**, not agent free will: the round counter and early stop,
  schema validation, citation check, verifier gate, cost cap and the `open_pr` gate (human request, approved diagnosis, deterministic
  patch and text checks: paths, `git apply --check`, size, Conventional Commits, slug format, no
  links) live in a Python pipeline.
- **Model per role via env vars:** `MODEL_PROVIDER` (`anthropic` | `bedrock`, ADR-0006),
  `AGENT_MODEL_ID`, `VERIFIER_MODEL_ID`, plus reasoning effort per role (`AGENT_EFFORT`,
  `VERIFIER_EFFORT`, default `high` for both; see Verified facts on why not temperature). Both Opus 5.6 for
  evaluation; Sonnet 5.6 may be used in development to save cost. Effort `medium` vs `high` is
  compared in the pilots.
- **Only a finished answer counts:** a run is an answer only if it ends in `end_turn`, or in `tool_use` with a
  validated structured output (how Strands ends those). Any other stop reason (e.g. `refusal`) is
  recorded, and its text is never shown or parsed. No
  automatic fallback to another model: it would mix models in the evaluation (ADR-0006).
- **Append-only history** (preserved thinking, see Verified facts): the system prompt, the tool list and past
  messages never change within a session. So the structured output model is set on the agent from
  the first call, never added at the end, and Strands' default 40-message sliding window is off.
- **Cost cap per run** (`RUN_COST_CAP_USD`): aggregated usage is checked after every model call;
  the run aborts cleanly (recorded as `aborted_cost_cap`) if exceeded.

## Ports and adapters

The core must not depend on Slack or AgentCore; it runs locally (CLI) against local MCP servers,
calling the Claude API directly. Minimum ports:

| Port | Local adapter | Cloud adapter |
|---|---|---|
| Model (`MODEL_PROVIDER`) | Claude API, API key from `.env`; `bedrock` fallback | Claude API, workload identity federation with the Runtime role (no stored key); `bedrock` fallback |
| Tools (`TOOLS_MODE`) | `replay`: own MCP servers (incl. `github`, which records the PR flow) | `replay`: own servers; `real`: official MCP servers — both via AgentCore Gateway; Cedar denies every write except the PR flow on the demo repo |
| Session memory | Local file (`runs/sessions/`) | AgentCore Memory (short-term only) |
| Step publisher | Console | Slack (streaming + plan/task cards) |

CLI accepts: scenario, an alert or a free question, and a session id (to simulate thread follow-ups).

## Skills

- **Skills:** diagnostic procedures as versioned `SKILL.md` files, loaded with Strands' `AgentSkills`
  plugin. Flat layout, one folder per skill in the standard Agent Skills format:
  `skills/<skill-name>/SKILL.md` (e.g. `oom-diagnosis`, `bad-deploy-diagnosis`,
  `slow-dependency-diagnosis`, `cert-config-diagnosis`). Written in step 1.4.

## Model

- **Model: Claude Opus 5.6 through the Claude API** (ADR-0006, amended 2026-12-28). Bedrock gates frontier Claude models
  per account and this account only gets up to Opus 4.6, so Bedrock is the fallback adapter.
  The Runtime authenticates with workload identity federation: its IAM role gets an STS web identity
  token (audience `https://api.anthropic.com`) that the Anthropic SDK exchanges for a short-lived
  token. The federation rule matches the Runtime role ARN exactly (the Console accepts role ARNs
  only). Organization, service account, rule and workspace ids are not secrets (Terraform env vars).

## Verified facts

- Strands: `ConcurrentToolExecutor` is the default tool executor (parallel tool calls in one turn).
  `AgentSkills` plugin (`strands.vended_plugins.skills`) loads SKILL.md directories.
- **Claude Opus 5.6 / Sonnet 5.6 (verified 2026-12-28, ADR-0006):** sampling parameters
  (`temperature`, `top_p`, `top_k`) are rejected with a 400; thinking is always on and depth is
  controlled with `effort` (`low|medium|high|xhigh|max`, default `medium` on both). First-party
  prices: Opus 5.6 $4 / $20 per MTok (cache read $0.20), Sonnet 5.6 $2 / $10 (cache read $0.10).
  Opus 5.6 needs 30-day data retention (the project's workspace has it).
  - Forced `tool_choice` (`any`/`tool`) is rejected with a 400. Strands 1.69 does not know the 5.6
    ids: it forces the tool once, gets the 400 and falls back to native structured output. Setting
    `model_info=ModelInfo(capabilities=ModelCapabilities(forced_tool_choice=False,
    native_structured_output=True))` on the model avoids the wasted call (step 1.3).
  - Preserved thinking: changing `system`, `tools` or past messages makes the API reject the
    replayed thinking blocks with a 400; Strands retries without them, so the reasoning is lost.
  - `schema_enforcement_failed` (HTTP 200) is a possible stop reason with structured output: discard
    the output and retry a limited number of times (step 1.3).
  Bedrock pricing is set separately by AWS → verify before filling
  the price table.
- Anthropic Tool Search on Bedrock: InvokeModel only, not Converse (Strands uses Converse). Not a
  constraint with the Claude API adapter (ADR-0006).
- **Model access (verified 2026-12-12/13, ADR-0006):** on this AWS account Bedrock serves Claude up
  to Opus 4.6 / Sonnet 4.6 (after the Anthropic use-case form, `PutUseCaseForModelAccess`); Opus 4.7
  and newer, Sonnet 5 / 5.5 and Opus 5.5 return 403 "not available for this account" (per-account
  gating on history/spend). Claude Platform on AWS sign-up fails ("registration is incomplete or
  revoked"). The Claude API answers `claude-opus-5-6` (API key; WIF configured in the Console).
  Strands: `AnthropicModel` (`strands.models.anthropic`, extra `strands-agents[anthropic]`);
  it accepts WIF `credentials` via `client_args` (verified 2026-12-14, and with Opus 5.6 in the
  Runtime on 2026-12-28).
