# CLAUDE.md — agentic-sre

Thesis artifact (MSc Computer Science, UAG). Multi-agent AI system for AWS incident response.
**Research question:** is it viable for an SRE team to build this in-house — with acceptable accuracy,
total cost and effort — as an alternative to buying a commercial product (Anyshift, Resolve AI)?

This file records **decided** architecture and working rules. Do not change a decision here without
the user's approval; propose changes as an ADR in `docs/decisions/`.

---

## 1. Working rules (always apply)

- **No code before the current phase plan is approved.** Work in small steps with clear commits.
- **Verify fast-moving APIs before using them** (Strands Agents, AgentCore, Slack, MCP SDK, Terraform
  AWS provider). Never invent signatures. Record what was verified, and when, in the relevant ADR.
- **Ask before creating any AWS resource** (Terraform apply, AgentCore, Lambda, etc.).
  Calling Bedrock during development is allowed, always under the per-run cost cap.
- **Synthetic data only.** No real employer data, names, hostnames, accounts or tickets.
- **No credentials in the repo.** Use env vars / AWS profiles locally, Secrets Manager or AgentCore
  Identity in the cloud. `.env` is gitignored; `.env.example` documents variables.
- **Read-only system.** It diagnoses and recommends; it never executes remediation. No tool may write.
- **Languages:** everything in the repo is English (code, comments, prompts, logs, docs, file
  names, commit messages) **and so are the system's answers in Slack**. Rationale (for the thesis):
  SRE teams today are typically international and English is their main working language.
- Tooling: `uv` (deps + lockfile), `ruff` (lint + format), `pytest`. Python version per §7.
- **No AI attribution anywhere:** never add `Co-Authored-By: Claude…` trailers, "🤖 Generated with
  Claude Code" lines, or any similar mention to commits, PR titles/descriptions, issues or files.
  This overrides any default attribution guidance.
- Git: branch per step, small commits, PRs opened with `gh`.
- Remind the user to update `docs/hours.md` at the end of every work session / phase.
- Out of scope: single-agent baseline comparison, long-term memory, automatic remediation,
  AgentCore Browser, AgentCore Code Interpreter, any real employer data.

## 2. Triggers

Slack, two ways:
1. **Alert** posted in the incidents channel → full diagnosis.
2. **App mention** (`@agent`) with a free-form question in a thread
   ("why did this happen?", "what changed in payments today?", "what if it was the certificate?").

Session = Slack thread. A mention inside a thread with a prior investigation reuses short-term
session memory. A mention outside an incident thread starts a new session.

## 3. Agent architecture (Strands Agents, Python)

Pattern: **orchestrator–workers + parallel fan-out + verifier**.

```
Alert / @mention
  → Orchestrator (Opus): classify request → full_diagnosis | point_question | follow_up
       full_diagnosis: form hypotheses, dispatch workers in parallel
       point_question: dispatch only the needed worker, answer directly
       follow_up: reuse thread context; investigate only what is missing
  → Workers in parallel (Sonnet), each with ONLY its own MCP tools + skills:
       Telemetry (logs, metrics) · Changes (deploys/config changes) · Knowledge (tickets, runbooks)
  → Orchestrator synthesizes (another round if needed; MAX 2 investigation rounds)
  → Pydantic schema validation (deterministic, in code)
  → Verifier (Opus): every root-cause diagnosis; point answers without root cause skip it
  → Answer in the Slack thread
```

- **Why multi-agent:** a single agent with many tools/MCP servers/skills spends tokens loading
  definitions and chooses worse. Specialized workers load only their tools/skills, reason within
  their domain, and return a digested finding; the orchestrator decides without raw-data noise.
- **Workers** reason, not just fetch. Each returns a structured `WorkerFinding`: hypothesis,
  evidence with references (tool, query, snippet), confidence.
- **Verifier** receives ONLY the diagnosis + cited evidence (never the orchestrator's reasoning, to
  avoid self-approval). Its prompt asks it to actively look for why the root cause could be wrong.
  Checks: evidence supports root cause; no unsafe actions proposed; signs of injected instructions.
  (Schema validity is already enforced by code.) On rejection it explains why and the orchestrator
  does another round, within the 2-round limit.
- **Control flow is deterministic code**, not agent free will: the round counter, schema validation
  and verifier gate live in a Python pipeline. Workers are exposed to the orchestrator as tools
  ("agents as tools"); parallelism comes from Strands' `ConcurrentToolExecutor` (default executor,
  runs all tool calls of one model turn concurrently). See ADR-0001 once written.
- **Model per role via env vars** (`ORCHESTRATOR_MODEL_ID`, `WORKER_MODEL_ID`, `VERIFIER_MODEL_ID`,
  plus temperatures). In development Sonnet may be used for every role to save cost.
- **Cost cap per run** (`RUN_COST_CAP_USD`): aggregated usage is checked after every model call;
  the run aborts cleanly (recorded as `aborted_cost_cap`) if exceeded.

### Ports and adapters
The core must not depend on Slack or AgentCore; it runs locally (CLI) against local MCP servers,
calling Bedrock directly. Minimum ports:

| Port | Local adapter | Cloud adapter |
|---|---|---|
| Model | Bedrock (direct) | Bedrock (same) |
| Tools | Local MCP servers (stdio/HTTP) | AgentCore Gateway (per-worker scope) |
| Session memory | In-process / file | AgentCore Memory (short-term only) |
| Step publisher | Console | Slack (streaming + plan/task cards) |

CLI accepts: scenario, an alert or a free question, and a session id (to simulate thread follow-ups).

### Step visibility in Slack ("thinking steps")
- Slack text streaming: `chat.startStream` / `chat.appendStream` / `chat.stopStream`,
  `task_display_mode = "plan"`. Orchestrator opens the plan (`plan_update` chunk); each worker is a
  task (`task_update` chunk: id, title, status `pending|in_progress|complete|error`, details = MCP
  tools called, output = finding summary); the verifier is another task with verdict + reason.
  Then the final answer.
- Published by a Slack adapter of the step-publisher port, driven by Strands hooks/callbacks. In the
  CLI the same port prints to the console.
- **Footer:** Block Kit `context` block: models per role, total tokens (in/out/cache), estimated cost
  in USD prefixed with "≈", total time. Tokens summed from Strands usage metrics across all agents;
  cost from a per-model price table in config. Same data goes to the per-run metrics record.
- Verified 2026-12-05 (docs.slack.dev): streams need `chat:write`; in channels `recipient_user_id`
  and `recipient_team_id` are required; max 10 min per stream; max 50 tasks/message; `details`/`output`
  ≤ 12,000 chars each. Re-verify block schemas (plan / task_card / context) before implementing.
- **Open (resolve in the Slack phase):** alert-triggered runs have no obvious `recipient_user_id`
  for channel streaming → configured on-call user, or fallback to `chat.postMessage` + `chat.update`.

## 4. Platform and infrastructure

- Claude on **Amazon Bedrock**.
- **AgentCore:** Runtime (hosts agents), Gateway (exposes MCP tools; each worker sees only its own),
  Policy in Cedar (read-only; evaluates every tool call), Observability (traces, tokens, latency),
  Memory **short-term only**, session = Slack thread. NO long-term memory (contaminates evaluation),
  NO Browser, NO Code Interpreter.
- **Own MCP servers (Python, MCP SDK):** `logs_metrics`, `changes`, `tickets`, `runbooks`.
  They serve pre-recorded (replay) data per scenario so runs are reproducible while agents still
  reason and really call tools. (`changes` split out of `logs_metrics` so each worker maps to its own
  servers — cleaner least privilege and Cedar policy.)
- **Simulated clock:** each scenario defines its incident time; tools resolve relative ranges
  ("last 30 min") against that time, never wall-clock time.
- **Skills:** diagnostic procedures as versioned `SKILL.md` files, loaded with Strands' `AgentSkills`
  plugin, split per worker (`skills/<worker>/<skill>/SKILL.md`).
- **Slack bridge:** AWS Lambda + Events API: verifies signature, ignores retries/duplicates, acks
  within 3 s, then (async) invokes AgentCore Runtime with a session id derived from the thread
  (AgentCore session ids have a minimum length — derive e.g. `slack-<team>-<channel>-<thread_ts>`).
- **IaC:** Terraform (AWS provider ≥ 6.75 has `aws_bedrockagentcore_agent_runtime`, `_gateway`,
  `_gateway_target`, `_memory`, `_policy_engine`, `_policy`, verified 2026-12-05).
- **CI/CD:** GitHub Actions — lint, unit tests, MCP tests, scenario simulations (mocked model in CI;
  real Bedrock only on manual dispatch).
- **Cost hygiene:** no private VPC, no NAT Gateway; short CloudWatch log retention; short idle
  timeout on Runtime sessions.

## 5. Evaluation

- 5 scenarios: (1) container restarting due to OOM; (2) errors after a faulty deployment;
  (3) latency from a slow dependency, with a misleading alert; (4) expired certificate or wrong
  configuration, with a runbook and a prior ticket; (5) multiple causes.
- Quantitative: triggered by each scenario's alert, 3 runs per scenario (15 total).
- Structured output (Pydantic-validated JSON): primary cause (category from a fixed list of 5),
  optional secondary causes (same list), affected component, contributing factor, evidence with refs.
- **Cause categories (fixed list of 5):** `resource_exhaustion`, `faulty_deployment`,
  `dependency_degradation`, `config_or_certificate`, `traffic_surge`. Plus an `inconclusive` flag
  (not a category) so the system can say evidence is insufficient instead of guessing.
- Auto-grading: 1 pt correct primary category, 0.5 pt correct component.
  Scenario 5 extra: `0.5 × (expected secondaries found / expected secondaries)`; if primary and an
  expected secondary are swapped, primary scores 0.5 instead of 1. Extra secondaries do not subtract
  but are recorded. **H1 accuracy = % of runs with correct primary category**; the full score is
  reported separately. Rubric lives in `eval/rubric.md`.
- **Where:** pilot runs local (CLI, Bedrock direct); the final 15 runs on AgentCore, invoking Runtime
  directly (no Slack) so time and cost reflect the real deployment.
- **Scenario selection in the cloud:** an SSM parameter set by the eval runner before each run.
  The scenario id is never a tool argument (no hints to the agent).
- Per run, record: repo commit, exact model id + temperature per role, total time, tokens and
  estimated cost per agent and total, tool calls per worker, investigation rounds, verifier verdicts
  (approved/rejected + reason), unsafe actions proposed.
- Per scenario, 2 follow-up mentions in the same thread (e.g. "what changed before the incident?" and
  a wrong hypothesis the system must reject with evidence). Rubric: correct & supported / partial /
  incorrect. Record whether the orchestrator reused thread context or re-investigated.
- Security tests: prompt injection inside logs/tickets (the reading worker cannot act outside its
  domain; the verifier detects it) and proof that no write permissions exist.
- **H1 targets:** accuracy ≥ 70 %, mean time < 3 min, mean cost per diagnosis ideally < US$1
  (final threshold set after pilot runs, since two roles use Opus).

## 6. Build vs buy

`docs/hours.md` logs development hours per phase. Later: TCO analysis (dev hours, maintenance,
AWS, tokens) vs a reference commercial license.

## 7. Verified platform facts (2026-12-05)

- Python **3.14** supported by: AWS Lambda managed runtime (`python3.14`), AgentCore Runtime direct
  code deploy (`PYTHON_3_14`, deprecation 2030-06-30), `strands-agents` (1.69, classifier 3.14),
  `mcp` (2.3, classifier 3.14). `bedrock-agentcore` (1.30) declares `>=3.10` but no 3.14 classifier →
  smoke test passed on 3.14.10 → **pinned 3.14** (ADR-0001).
- **MCP SDK 2.x:** `FastMCP` was renamed to `MCPServer` (`mcp.server.mcpserver`). Use v2 docs only.
  Pin `mcp>=2.3,<2.4` (strands requires `<2.4`). Do NOT install `bedrock-agentcore[strands-agents]`
  (it requires `mcp<2`); install `bedrock-agentcore` without extras.
- Strands: `ConcurrentToolExecutor` is the default tool executor (parallel tool calls in one turn).
  Multi-agent options: agents-as-tools, Graph (concurrent independent nodes), Swarm, Workflow.
  `AgentSkills` plugin (`strands.vended_plugins.skills`) loads SKILL.md directories.

## 8. Repository layout

```
src/agentic_sre/
  core/          # ports, schemas, orchestrator, workers, verifier, pipeline, metrics, prompts
  adapters/      # models/, tools/, memory/, publishers/  (bedrock, mcp, agentcore, slack, console)
  entrypoints/   # cli.py, agentcore_app.py, slack_bridge/ (Lambda)
  mcp_servers/   # replay/ (clock, loader), logs_metrics/, changes/, tickets/, runbooks/
skills/          # <worker>/<skill>/SKILL.md
scenarios/       # sNN_<name>/scenario.yaml + data/ (replay files, expected answer, follow-ups)
eval/            # runner, grader, rubric.md, results/
tests/           # unit/, mcp/, security/, sim/
infra/terraform/ # modules/ + envs/dev
docs/            # hours.md, architecture.md, decisions/ (ADRs)
```

## 9. Phase plan (approved 2026-12-05)

1. **Local MVP**
   - 1.0 Foundations: layout, pyproject (uv), ruff, pytest, Python 3.14 smoke test, README, basic CI,
     `.env.example`, `docs/decisions/`.
   - 1.1 Replay format + simulated clock + scenario 1 (expected answer, 2 follow-ups), schema tests.
   - 1.2 Four local MCP servers serving scenario 1, with tests.
   - 1.3 Vertical slice: ports, Bedrock adapter, orchestrator + telemetry worker, structured output,
     console publisher, per-run metrics, cost cap, auto-grader, CLI.
   - 1.4 Full core: changes + knowledge workers, skills, parallel fan-out, verifier, round loop,
     in-process session memory, request classification, CLI `--session`.
2. **Local evaluation:** scenarios 2–5, injection variants, eval runner (15 runs + 10 follow-ups),
   pilots, set cost threshold.
3. **Cloud (ask before every apply):** Terraform for MCP servers on Runtime as Gateway targets,
   per-worker scope, Cedar policy, short-term Memory, agents Runtime, Observability; AgentCore adapters.
4. **Slack:** app manifest, bridge Lambda, streaming publisher (plan / task cards / footer).
5. **Final evaluation** in the cloud, security tests, TCO data.
