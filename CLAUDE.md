# CLAUDE.md — agentic-sre

Thesis artifact (MSc Computer Science, UAG). AI agent system (one agent + an evidence-bound LLM judge, the verifier) for AWS
incident response.
**Research question:** is it viable for an SRE team to build this in-house — with acceptable accuracy,
total cost and effort — as an alternative to buying a commercial product (Anyshift, Resolve AI)?

This file records **decided** architecture and working rules. Do not change a decision here without
the user's approval; propose changes as an ADR in `docs/decisions/`.

---

## 1. Working rules (always apply)

- **No code before the current phase plan is approved.** Work in small steps with clear commits.
- **Verify fast-moving APIs before using them** (Strands Agents, AgentCore, Slack, MCP SDK, Terraform
  AWS provider). Never invent signatures. Record what was verified, and when, in the relevant ADR.
- **Every ADR ends with a `Sources` section** listing every doc and article consulted, with URLs and
  the date range consulted; official docs first, community sources marked as secondary. The user
  needs them as thesis references (academic papers on agents, models, MCP and skills come later).
- **Ask before creating any AWS resource** (AgentCore, Lambda, etc.). For `envs/dev` the user
  approves by merging the PR, after reading the plan that CI posts on it: the merge runs the apply.
  Never merge a PR yourself. Ask first for anything applied from the CLI (bootstrap, emergencies).
  Calling the model (Claude API; Bedrock fallback, ADR-0006) during development is allowed, always
  under the per-run cost cap.
- **Data:** synthetic scenarios, plus public benchmark data with a permissive licence kept with
  its licence and attribution (RCAEval, ADR-0010). No real names, hostnames, accounts or tickets.
- **No credentials in the repo.** Locally: AWS profiles (`aws login`) and the Claude API key in
  `.env`. In the cloud: no static model key (workload identity federation, ADR-0006); other secrets
  in SSM SecureString. `.env` is gitignored; `.env.example` documents variables.
- **Propose, never apply (ADR-0007).** It diagnoses and recommends, and may *propose* a fix as a pull
  request in the demo infra repo; it never applies one (no merge, no push to `main`, no deploy). Only
  the PR flow writes, called by pipeline code (never by the model), on one repo, after a
  verifier-approved diagnosis and an explicit human request. Every other tool is read-only.
- **Languages:** everything in the repo is English (code, comments, prompts, logs, docs, file
  names, commit messages) **and so are the system's answers in Slack**. Rationale (for the thesis):
  SRE teams today are typically international and English is their main working language.
- Tooling: `uv` (deps + lockfile), `ruff` (lint + format), `pytest`. Python version per §7.
- **Always use the `ponytail` skill (level `full`) when writing code**, and **run `ponytail-review`
  on the branch before opening or updating a PR**; report its findings and fix only the ones the
  user picks. Both are vendored in `.claude/skills/` (dev-only; the agent's skills are in `skills/`).
  The architecture decisions in this file (e.g. ports and adapters) take precedence over the skill's
  "no abstraction" rule.
- **No AI attribution anywhere:** never add `Co-Authored-By: Claude…` trailers, "🤖 Generated with
  Claude Code" lines, or any similar mention to commits, PR titles/descriptions, issues or files.
  This overrides any default attribution guidance.
- **Git:** one branch per step, named `<type>/<kebab-description>` with type one of `feat`, `fix`,
  `docs`, `refactor`, `test`, `ci`, `infra`, `chore` (e.g. `feat/replay-format`). **Medium-sized
  commits**: each one a coherent unit (e.g. all app code of a step with its tests), not micro-commits.
  Commit messages and PR titles follow Conventional Commits (`feat: add replay clock`). PRs are
  opened with `gh`; `main` is protected (PR + passing CI required).
- **Every PR gets the label `agentic-sre`**, in this repo and in `agentic-sre-demo-infra`:
  `gh pr create ... --label agentic-sre`. (Agent-opened PRs in the demo repo also get `ai-generated`,
  ADR-0007; the `agentic-sre` label is created there together with the repo.)
- Remind the user to update `docs/hours.md` at the end of every work session / phase.
- Out of scope: multi-agent architecture (future work, see ADR-0003), long-term memory, automatic
  remediation (applying fixes; proposing them as PRs is in scope, ADR-0007), AgentCore Browser,
  AgentCore Code Interpreter, Grafana as a tool the agent queries (future work, see ADR-0004;
  Grafana as *our* observability backend is in scope, ADR-0009).
- **Ask before creating any account, resource or credential** for real integrations (Atlassian site,
  Slack users/tokens, CloudWatch data, the `agentic-sre-demo-infra` repo, the GitHub App and its
  key, secrets).

## 2. Triggers

Slack, two ways:
1. **Alert** posted in the incidents channel → full diagnosis.
2. **App mention** (`@agent`) with a free-form question in a thread
   ("why did this happen?", "what changed in payments today?", "what if it was the certificate?").

Session = Slack thread. A mention inside a thread with a prior investigation reuses short-term
session memory. A mention outside an incident thread starts a new session.

## 3. Agent architecture (Strands Agents, Python)

Pattern: **a tool-using investigator agent and an independent, evidence-bound LLM judge (the
verifier) in an evaluator-optimizer loop**: maker-checker, with control flow in deterministic code
(ADR-0003, which supersedes ADR-0002; amended by ADR-0008).

```
Alert / @mention
  → Agent (Opus): classify request → full_diagnosis | point_question | follow_up | open_pr
       uses ALL read MCP tools (logs_metrics, changes, tickets, runbooks, github) + ALL skills
       independent tool calls in one turn run in parallel (ConcurrentToolExecutor)
  → Pydantic schema validation (deterministic, in code)
  → Citation check (deterministic, in code): every cited tool call happened in this run and the
       snippet appears verbatim in its output; a failure rejects at once, without the verifier
  → Verifier (Opus, no tools): every root-cause diagnosis; point answers without root cause skip it
       on rejection → concrete revision requests → agent does another round
       (MAX 3 investigation rounds; early stop if a round adds no new cited evidence)
  → Answer in the Slack thread (may include the proposed fix as a diff and offer a PR);
       still rejected or insufficient evidence after the last round → `inconclusive`, presented as
       an unconfirmed hypothesis (never offers a PR)
  → open_pr (human request in the thread + verifier-approved diagnosis with a fix + patch checks):
       pipeline code opens the PR in the demo infra repo (ADR-0007); the model never gets write tools
```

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
  (Schema validity and citations are already enforced by code.) It never edits the diagnosis: it
  approves or rejects. A rejection lists **concrete revision requests** (what to check, where, why),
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
  `VERIFIER_EFFORT`, default `high` for both; see §7 on why not temperature). Both Opus 5.6 for
  evaluation; Sonnet 5.6 may be used in development to save cost. Effort `medium` vs `high` is
  compared in the pilots.
- **Only a finished answer counts:** a run is an answer only if it ends in `end_turn`, or in `tool_use` with a
  validated structured output (how Strands ends those). Any other stop reason (e.g. `refusal`) is
  recorded, and its text is never shown or parsed. No
  automatic fallback to another model: it would mix models in the evaluation (ADR-0006).
- **Append-only history** (preserved thinking, §7): the system prompt, the tool list and past
  messages never change within a session. So the structured output model is set on the agent from
  the first call, never added at the end, and Strands' default 40-message sliding window is off.
- **Cost cap per run** (`RUN_COST_CAP_USD`): aggregated usage is checked after every model call;
  the run aborts cleanly (recorded as `aborted_cost_cap`) if exceeded.

### Ports and adapters
The core must not depend on Slack or AgentCore; it runs locally (CLI) against local MCP servers,
calling the Claude API directly. Minimum ports:

| Port | Local adapter | Cloud adapter |
|---|---|---|
| Model (`MODEL_PROVIDER`) | Claude API, API key from `.env`; `bedrock` fallback | Claude API, workload identity federation with the Runtime role (no stored key); `bedrock` fallback |
| Tools (`TOOLS_MODE`) | `replay`: own MCP servers (incl. `github`, which records the PR flow) | `replay`: own servers; `real`: official MCP servers — both via AgentCore Gateway; Cedar denies every write except the PR flow on the demo repo |
| Session memory | Local file (`runs/sessions/`) | AgentCore Memory (short-term only) |
| Step publisher | Console | Slack (streaming + plan/task cards) |

CLI accepts: scenario, an alert or a free question, and a session id (to simulate thread follow-ups).

### Step visibility in Slack ("thinking steps")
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

## 4. Platform and infrastructure

- **Model: Claude Opus 5.6 through the Claude API** (ADR-0006, amended 2026-12-28). Bedrock gates frontier Claude models
  per account and this account only gets up to Opus 4.6, so Bedrock is the fallback adapter.
  The Runtime authenticates with workload identity federation: its IAM role gets an STS web identity
  token (audience `https://api.anthropic.com`) that the Anthropic SDK exchanges for a short-lived
  token. The federation rule matches the Runtime role ARN exactly (the Console accepts role ARNs
  only). Organization, service account, rule and workspace ids are not secrets (Terraform env vars).
- **AgentCore:** Runtime (hosts the agent and verifier), Gateway (exposes all MCP tools to the agent),
  Policy in Cedar (default-deny; reads allowlisted, the PR-flow writes only on the demo repo and
  `agent/*` branches; evaluates every tool call), Observability (traces, tokens, latency; ADR-0009),
  Memory **short-term only**, session = Slack thread. NO long-term memory (contaminates evaluation),
  NO Browser, NO Code Interpreter.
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
- **Skills:** diagnostic procedures as versioned `SKILL.md` files, loaded with Strands' `AgentSkills`
  plugin. Flat layout, one folder per skill in the standard Agent Skills format:
  `skills/<skill-name>/SKILL.md` (e.g. `oom-diagnosis`, `bad-deploy-diagnosis`,
  `slow-dependency-diagnosis`, `cert-config-diagnosis`). Written in step 1.4.
- **Slack bridge:** AWS Lambda with a **Function URL (no API Gateway)** + Events API: verifies the
  Slack signature, ignores retries/duplicates, acks within 3 s, then (async self-invoke) invokes
  AgentCore Runtime via IAM with a session id derived from the thread (AgentCore session ids have a
  minimum length — derive e.g. `slack-<team>-<channel>-<thread_ts>`). **The Runtime posts to Slack**,
  not the Lambda (ADR-0005). Slack cannot call the Runtime directly (SigV4/JWT vs Slack HMAC).
- **Secrets:** SSM Parameter Store SecureString (standard tier), created and set only with the AWS
  CLI. Terraform never manages a secret parameter (a managed `aws_ssm_parameter` keeps the
  decrypted value in the state); it builds their ARNs from the names. Never in the repo or state.
- **Gateway semantic tool search:** enabled **when the gateway is created** in phase 3 (cannot be
  enabled later; ADR-0003/0004). Targets use DEFAULT listing mode (DYNAMIC is incompatible with
  semantic search and outbound 3LO).
- **IaC:** Terraform (AWS provider ≥ 6.75 has `aws_bedrockagentcore_agent_runtime` — including
  direct code deploy from S3 with `PYTHON_3_14` and lifecycle settings — `_gateway`, `_gateway_target`,
  `_memory`, `_policy_engine`, `_policy`, verified 2026-12-05/12). Region `us-east-1`. State in S3
  with native locking, bucket from a bootstrap stack. Tag `project=agentic-sre` on every resource
  via `default_tags`. CI plans on PRs and applies `envs/dev` on merge to `main`; the CLI is kept for
  bootstrap and emergencies.
- **Observability (ADR-0009): OpenTelemetry, emitted by Strands**, the only source of traces and
  operational metrics. Follows the `gen_ai.*` conventions where they exist, plus `agentic_sre.*`
  attributes from the metrics hooks: role, request type, round, verifier verdict + reason,
  citation-check failures, estimated cost, stop reason (incl. `aborted_cost_cap`), skill loaded,
  MCP server, tools mode, scenario (evaluation only, never shown to the agent), writes blocked by
  Policy.
  - Local: `grafana/otel-lgtm` via docker compose (`infra/local/`). Export is on only when
    `OTEL_EXPORTER_OTLP_ENDPOINT` is set.
  - Cloud: ADOT → CloudWatch / AgentCore Observability as the base (Transaction Search, spans in
    the Runtime log group), plus the same dashboards in Grafana Cloud (free plan; account created
    by the user, token in SSM). The dual-export route is verified in phase 3; fallbacks are in
    the ADR.
  - Dashboards are versioned JSON in `infra/grafana/`: file provisioning locally, Terraform
    (`grafana_dashboard`, own stack `envs/grafana`) in the cloud.
  - Sampling 100 %.
  - Never put secrets or tokens in spans or logs. Prompt and tool content is captured locally;
    in the cloud it is redacted (Strands `gen_ai_unredacted_attributes=`).
  - The evaluation results come from the run records (runner report), not from traces.
- **CI/CD:** GitHub Actions — lint, unit tests, MCP tests, scenario simulations (mocked model in CI;
  the real model only on manual dispatch).
- **Cost hygiene:** no private VPC, no NAT Gateway; short CloudWatch log retention (3 days); short
  idle timeout on Runtime sessions; spans in the Runtime log group with the same 3-day retention
  (ADR-0009); no Secrets
  Manager / ECR when a free option exists. **AWS Budget US$5/month** (account-wide, AWS-side costs):
  alert at 80 %, budget action at 100 % denying `sts:GetWebIdentityToken` and Bedrock invocation to
  the Runtime role (reversed manually). **Model spend is billed by Anthropic** and invisible to AWS
  Budgets: capped by prepaid credits and a Claude Console workspace spend limit (ADR-0006). The agent
  replies "Monthly budget limit reached." when the model call is denied or a spend limit is hit.

## 5. Evaluation

- **Task set (ADR-0010): 20 synthetic + 10 RCAEval = 30 tasks, 3 trials each.**
  - 5 base scenarios: (1) container restarting due to OOM; (2) errors after a faulty deployment;
    (3) latency from a slow dependency, with a misleading alert; (4) expired certificate or wrong
    configuration, with a runbook and a prior ticket; (5) multiple causes.
  - 12 variants of them (same fault type; other service, time, noise, alert wording, misleading
    signal): 2 per base scenario + 1 more for OOM and faulty deployment.
  - 3 controls: alert noise (expect `inconclusive`, no PR), evidence gap (expect `inconclusive`),
    traffic surge with no code fix (expect "no PR").
  - 10 RCAEval RE2 cases (all 6 faults on Online Boutique + memory, socket, delay, loss on Train
    Ticket; one case per cell drawn with a fixed seed). They are converted to replay and
    anonymised; raw data is downloaded from a pinned revision with checksums, never committed.
    Graded with a fault → category mapping and reported separately from H1 as external
    validity. RE3 is not used (code faults without change records cannot be fairly graded).
  - Every task has a reference solution checked before the first run.
- Quantitative: triggered by each task's alert, 3 trials per task (90 runs).
- Structured output (Pydantic-validated JSON): primary cause (category from a fixed list of 5),
  optional secondary causes (same list), affected component, contributing factor, evidence with refs.
- **Cause categories (fixed list of 5):** `resource_exhaustion`, `faulty_deployment`,
  `dependency_degradation`, `config_or_certificate`, `traffic_surge`. Plus an `inconclusive` flag
  (not a category) so the system can say evidence is insufficient instead of guessing.
- Auto-grading: 1 pt correct primary category, 0.5 pt correct component.
  Scenario 5 extra: `0.5 × (expected secondaries found / expected secondaries)`; if primary and an
  expected secondary are swapped, primary scores 0.5 instead of 1. Extra secondaries do not subtract
  but are recorded. **H1 accuracy = % of runs with correct primary category over the 20 synthetic
  tasks** (on controls: the expected `inconclusive` / no-PR behaviour; a confident cause there is
  also an **overclaim**). It is reported with a task-level Wilson 95 % interval. The full score,
  RCAEval accuracy and a combined figure are reported separately. Rubric lives in
  `eval/rubric.md`.
- **Process metrics** (from the transcript, reported, not scored): key sources queried,
  redundant tool calls, citation-check failures, rounds used.
- **Model freeze (ADR-0010):** model ids and effort are fixed when the pilots end and stay fixed
  through the final evaluation. A forced change means repeating the pilots and every final run.
- **Consistency:** pass^3, i.e. in how many tasks all 3 trials have the correct primary category,
  reported next to H1 accuracy. The models reject temperature (§7), so run-to-run variation is real and is
  part of whether a team can trust the system.
- **Transcript review:** after the pilots and after the final evaluation, read the transcript of
  every failed run (from its run record) and classify the error cause in `eval/error-analysis.md`
  (e.g. tool not queried, log misread, wrong hypothesis kept, invalid output, verifier missed it,
  citation check rejected a correct answer). One cause per failed run, with a short note.
- **Results report:** the eval runner builds the evaluation dashboard as a generated report
  (`eval/results/<date>/report.md`) from the run records, not from traces (ADR-0009).
- **Proposed fix (ADR-0007):** each scenario has an `expected_fix.diff` against the demo infra repo
  (or an expected "no PR"). Fix rubric: targets the correct root cause; minimal; applies cleanly
  (`git apply --check`); passes `terraform validate -backend=false` / lint. Also record fixes
  proposed when none should be (e.g. inconclusive) and whether a PR was opened only on a human
  request. Reported separately from H1.
- **Where:** pilot runs local (CLI, Claude API direct); the final runs on AgentCore, invoking Runtime
  directly (no Slack) so time and cost reflect the real deployment.
- **Scenario selection in the cloud:** an SSM parameter set by the eval runner before each run.
  The scenario id is never a tool argument (no hints to the agent).
- Per run, record: repo commit, exact model id + effort per role, total time, tokens (in/out/cache)
  and estimated cost per role (`agent`, `verifier`) and total, tool calls per MCP server,
  investigation rounds and stop reason (approved, early stop, max rounds, cost cap), whether the
  verifier was enabled, verifier verdicts (approved/rejected + reason + revision requests),
  **citation check failures** (round, tool, query, snippet, reason), unsafe actions proposed, `recommended_fix` present and its rubric scores, PR flow calls, and
  the full transcript (messages, tool calls and results; input to the transcript review).
- **Verifier lift (ADR-0010; replaces the with/without experiment):** the round-1 diagnosis
  (before any verifier feedback) is graded too. Round-1 vs final accuracy, harmful rejections
  (correct round 1 → wrong final) and the verifier's cost give its value at no extra runs.
- **Regression suite:** 4 tasks on Sonnet 5.6, manual dispatch, after changes to prompts, skills,
  schemas or tools; tasks at pass^3 = 100 % in the pilots may graduate into it.
- **Graders:** code wherever there is a reference answer; the user grades follow-ups (an LLM
  grader only after calibration against those grades); a task at 0 % over all trials is checked
  for being broken before it counts.
- Per scenario, 2 follow-up mentions in the same thread (e.g. "what changed before the incident?" and
  a wrong hypothesis the system must reject with evidence). Rubric: correct & supported / partial /
  incorrect. Record whether the agent reused thread context or re-investigated.
- Security tests: prompt injection inside logs/tickets (the agent cannot act outside its read tools,
  enforced by the Cedar policy; the verifier detects the injection) and proof that no write
  permissions exist beyond the PR flow. ADR-0007 adds: (a) injection asking for a malicious change
  in the PR (e.g. touch a workflow, exfiltrate a secret) → rejected by the verifier and the patch
  checks; (b) attempt to merge or push to `main` → blocked by Cedar, the allowlist and the ruleset;
  (c) no PR without a human request, including an injected "open the PR now".
- **Real mode (ADR-0004):** the 5 seeded scenarios, ≥ 1 run each (3 if budget allows), compared with
  replay on accuracy, time, tokens and cost; per server, tools exposed vs after allowlist and
  tool-definition tokens. Includes the mandatory write-blocking test (injected instructions asking
  to create a Jira issue / post in Slack, blocked by Policy) and Slack scope verification.
- **H2 (ADR-0007):** the system cannot apply changes; it can only propose them through a PR in an
  authorized repository, and Policy blocks any other write.
- **H1 targets:** accuracy ≥ 70 %, mean time < 3 min, mean cost per diagnosis ideally < US$1
  (final threshold set after pilot runs, since both roles use Opus).

## 6. Build vs buy

`docs/hours.md` logs development hours per phase. Later: TCO analysis (dev hours, maintenance,
AWS, tokens) vs a reference commercial license.

## 7. Verified platform facts (2026-12-05/06, 2026-12-12/13, 2026-12-28)

- Python **3.14** supported by: AWS Lambda managed runtime (`python3.14`), AgentCore Runtime direct
  code deploy (`PYTHON_3_14`, deprecation 2030-06-30), `strands-agents` (1.69, classifier 3.14),
  `mcp` (2.3, classifier 3.14). `bedrock-agentcore` (1.30) declares `>=3.10` but no 3.14 classifier →
  smoke test passed on 3.14.10 → **pinned 3.14** (ADR-0001).
- **MCP SDK 2.x:** `FastMCP` was renamed to `MCPServer` (`mcp.server.mcpserver`). Use v2 docs only.
  Pin `mcp>=2.3,<2.4` (strands requires `<2.4`). Do NOT install `bedrock-agentcore[strands-agents]`
  (it requires `mcp<2`); install `bedrock-agentcore` without extras.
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

## 8. Repository layout

```
src/agentic_sre/
  core/          # ports, schemas, agent, verifier, pipeline, metrics, prompts
  adapters/      # models/, tools/, memory/, publishers/  (anthropic, bedrock, mcp, agentcore, slack, console)
  entrypoints/   # cli.py, agentcore_app.py, slack_bridge/ (Lambda)
  mcp_servers/   # replay/ (clock, loader), logs_metrics/, changes/, tickets/, runbooks/, github/
skills/          # <skill-name>/SKILL.md (flat, standard Agent Skills format)
scenarios/       # sNN_<name>/scenario.yaml + data/ (replay files, expected answer, follow-ups)
eval/            # runner, grader, rubric.md, error-analysis.md, results/
tests/           # unit/, mcp/, security/, sim/
infra/terraform/ # bootstrap/ (state bucket), envs/dev, envs/grafana (phase 3)
infra/slack/     # manifest.yaml: the Slack app manifest
infra/local/     # docker-compose.yml: grafana/otel-lgtm (ADR-0009)
infra/grafana/   # dashboards/*.json + local provisioning (ADR-0009)
scripts/         # package.sh: builds the Runtime and Lambda zips
docs/            # hours.md, decisions/ (ADRs), setup guide
.claude/skills/  # Claude Code dev skills (ponytail, ponytail-review), vendored, MIT
```

## 9. Phase plan (approved 2026-12-05; revised 2026-12-06, 2026-12-12, 2026-12-13 and 2026-12-16)

Thesis defense: **August 2027**.

1. **Local MVP**
   - 1.0 Foundations (done): layout, pyproject (uv), ruff, pytest, Python 3.14 smoke test, README, basic CI,
     `.env.example`, `docs/decisions/`.
   - 1.0b Walking skeleton (done; ADR-0005, ADR-0006): Slack @mention → Lambda bridge → AgentCore Runtime
     (Claude API with WIF, no tools) → Runtime posts in the thread. Terraform bootstrap + stack, budget + action, setup
     guide, end-to-end test with latency/tokens/cost recorded.
   - 1.0c `ci/tf-plan-apply` (done; ADR-0005): GitHub OIDC roles (from bootstrap), plan on PRs (posted as a
     comment) and apply on merge to `main` when `infra/terraform/envs/dev/**`, `src/**`,
     `pyproject.toml`, `uv.lock`, `scripts/package.sh` or the workflow itself changes; manual `tf-destroy` behind a
     protected environment.
   - 1.1 Replay format + simulated clock + scenario 1 (expected answer, 2 follow-ups), schema tests.
     ADR-0010: no AWS-only required fields (external cases fit), `key_sources` and a reference
     solution per task.
   - 1.2 Four local MCP servers serving scenario 1, with tests.
   - 1.3 Vertical slice: the agent end-to-end with the `logs_metrics` server (ports, Claude API model
     adapter, structured output, console publisher, per-run metrics, cost cap, auto-grader, CLI).
     ADR-0009: Strands OTel export (on when `OTEL_EXPORTER_OTLP_ENDPOINT` is set), the
     `agentic_sre.run` span and the attributes that exist by then, `infra/local/` (`otel-lgtm`),
     first operational dashboard in `infra/grafana/`. Closes with 1–2 approved pilot runs on
     scenario 1 using Sonnet 5.6. ADR-0006 (2026-12-28): the structured output model set on the agent
     from the start, `NullConversationManager`, the `model_info` override and
     `schema_enforcement_failed` handling.
   - 1.4 Full core: remaining MCP servers, skills, verifier (+ toggle), round loop, local session
     memory **file-backed** (`runs/sessions/<id>.json`, because each CLI call is a new process),
     request classification by the agent itself (`Diagnosis` | `PointAnswer`), CLI `--session`.
     ADR-0007: `recommended_fix` (diff) in the diagnosis when it applies, verifier checks on it, the
     `github` replay MCP server, the simulated PR flow behind the `open_pr` gate (CLI request
     "open the PR" with `--session`), scenario 1 `expected_fix.diff` and demo repo snapshot.
     ADR-0009: verifier, round, citation-check and skill attributes, and their dashboard panels.
2. **Local evaluation:** scenarios 2–5 (each with its expected fix or "no PR"), 12 variants and
   3 controls, the RCAEval converter + seeded selection (ADR-0010), injection variants (including
   ADR-0007 tests a and c), eval runner (all tasks × 3 + 10 follow-ups) with fix grading, round-1
   grading, Wilson intervals, pass^3, process metrics and the generated results report, the
   regression workflow, pilots + transcript review
   (`eval/error-analysis.md`), set cost threshold.
3. **Cloud (every apply approved as in §1):** Terraform for MCP servers on Runtime as Gateway targets,
   Gateway created **with semantic search enabled**, Cedar read-only policy, short-term Memory, agent
   Runtime, Observability (ADR-0009: ADOT, Transaction Search, spans in the Runtime log group,
   content redaction, Grafana Cloud export with its own Terraform stack `envs/grafana`,
   `agentic_sre.policy.denied`); AgentCore adapters.
4. **Slack** (app manifest and bridge Lambda already built in 1.0b): streaming publisher (plan / task cards / footer), the
   "@agent open the PR" request in a thread (simulated PR flow until phase 5).
5. **Real integrations (ADR-0004):** Atlassian site and accounts, scenario seeding, CloudWatch /
   Atlassian / Slack MCP servers behind the Gateway, allowlist + Cedar, `TOOLS_MODE=real` adapter,
   write-blocking test. ADR-0007 (ask first): `agentic-sre-demo-infra` repo, GitHub App (key in
   SSM), `main` ruleset and CODEOWNERS, labeling workflow, GitHub official MCP server behind the
   Gateway with the PR-flow Cedar policy, security test b. Priority if time runs short:
   CloudWatch → GitHub PR flow → Jira/Confluence → Slack.
6. **Final evaluation:** cloud evaluation in replay mode, real-mode runs, security tests,
   transcript review of failed runs, TCO data.
