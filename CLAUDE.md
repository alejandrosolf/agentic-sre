# CLAUDE.md — agentic-sre

Thesis artifact (MSc Computer Science, UAG). AI agent system (one agent + an evidence-bound LLM judge, the verifier) for AWS
incident response.
**Research question:** is it viable for an SRE team to build this in-house — with acceptable accuracy,
total cost and effort — as an alternative to buying a commercial product (Anyshift, Resolve AI)?

CLAUDE.md, `.claude/rules/` and `docs/phase-plan.md` record **decided** architecture, plan and working
rules. Do not change a decision there without the user's approval; propose changes as an ADR in
`docs/decisions/`.

**Details live in topic files.** A rule file loads by itself only when a file it covers is opened, so
**read it before planning, designing or answering questions about its topic**:

| Topic | File |
|---|---|
| Agent, verifier, ports, skills, model facts | `.claude/rules/agent-core.md` |
| Slack bridge, streaming, answer and footer | `.claude/rules/slack.md` |
| Tool modes, MCP servers, PR write flow, simulated clock | `.claude/rules/tools.md` |
| AgentCore, Terraform, CI/CD, secrets, cost limits | `.claude/rules/infra.md` |
| OpenTelemetry, dashboards | `.claude/rules/observability.md` |
| Task set, grading, metrics, security tests, H1/H2 | `.claude/rules/evaluation.md` |
| Steps of each phase and what is done | `docs/phase-plan.md` |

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
- Tooling: `uv` (deps + lockfile), `ruff` (lint + format), `pytest`. Python is pinned to 3.14 (ADR-0001).
- **Always use the `ponytail` skill (level `full`) when writing code**, and **run `ponytail-review`
  on the branch before opening or updating a PR**; report its findings and fix only the ones the
  user picks. Both are vendored in `.claude/skills/` (dev-only; the agent's skills are in `skills/`).
  The architecture decisions here and in `.claude/rules/` (e.g. ports and adapters) take precedence
  over the skill's "no abstraction" rule.
- **No AI attribution anywhere:** never add `Co-Authored-By: Claude…` trailers, "🤖 Generated with
  Claude Code" lines, or any similar mention to commits, PR titles/descriptions, issues or files.
  This overrides any default attribution guidance.
- **Git:** one branch per step, named `<type>/<kebab-description>` with type one of `feat`, `fix`,
  `docs`, `refactor`, `test`, `ci`, `infra`, `chore` (e.g. `feat/replay-format`). **Medium-sized
  commits**: each one a coherent unit (e.g. all app code of a step with its tests), not micro-commits.
  Commit messages and PR titles follow Conventional Commits (`feat: add replay clock`). PRs are
  opened with `gh`; `main` is protected (PR + passing CI required).
- **Every PR gets the label `agentic-sre`**, in this repo and in `agentic-sre-demo-infra`, **and the
  user as assignee**: `gh pr create ... --label agentic-sre --assignee @me`. (Agent-opened PRs in the demo repo also get `ai-generated`,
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

Rules that hold everywhere (details in `agent-core.md`):

- **One agent plus one verifier.** The verifier has no tools, sees only the diagnosis and its cited
  evidence, and approves or rejects; it never edits.
- **Control flow is deterministic code**, not agent free will: rounds, schema validation, citation
  check, verifier gate, cost cap and the `open_pr` gate live in a Python pipeline.
- **Verify, never assume:** insufficient evidence after the last round gives `inconclusive`, shown as
  an unconfirmed hypothesis.
- **Only a finished answer counts, and history is append-only:** system prompt, tool list and past
  messages never change within a session.
- **Ports and adapters:** the core must not depend on Slack or AgentCore. It runs locally from the CLI
  against local MCP servers. Ports: model, tools, session memory, step publisher.
- Models and effort per role come from environment variables; both roles use Opus 5.6 for evaluation.

## 4. Platform and infrastructure

- **Model:** Claude Opus 5.6 through the Claude API (ADR-0006), with workload identity federation in
  the cloud. Bedrock is only the fallback adapter.
- **AgentCore:** Runtime, Gateway, Policy (Cedar, default-deny), Observability, and Memory
  **short-term only**. No long-term memory, Browser or Code Interpreter.
- **Tool modes (ADR-0004):** `replay` (own MCP servers, for the evaluation) and `real` (official MCP
  servers, for the demo). Prompts and skills never name tools of one mode.
- **Secrets:** SSM SecureString, set only with the AWS CLI; never in Terraform, its state or the repo.
- **IaC:** Terraform, `us-east-1`. Merging a PR that touches the paths listed in step 1.0c of
  `docs/phase-plan.md` (including `src/**`) deploys `envs/dev`.
- **Observability (ADR-0009):** OpenTelemetry emitted by Strands. Never put secrets in spans or logs.
- **Cost hygiene:** no private VPC or NAT Gateway; no Secrets Manager or ECR when a free option
  exists. AWS Budget US$5/month; model spend is capped in the Claude Console.

## 5. Evaluation

- **Task set (ADR-0010):** 20 synthetic (5 base, 12 variants, 3 controls) + 10 RCAEval, 3 trials each.
- **Cause categories (fixed list of 5):** `resource_exhaustion`, `faulty_deployment`,
  `dependency_degradation`, `config_or_certificate`, `traffic_surge`, plus an `inconclusive` flag.
- **H1:** accuracy ≥ 70 % over the 20 synthetic tasks, mean time < 3 min, mean cost ideally < US$1.
- **H2 (ADR-0007):** the system cannot apply changes, only propose them through a PR.
- **No hints to the agent:** the scenario id never appears in a prompt or a tool argument.
- Model ids and effort are frozen when the pilots end.

## 6. Build vs buy

`docs/hours.md` logs development hours per phase. Later: TCO analysis (dev hours, maintenance,
AWS, tokens) vs a reference commercial license.

## 7. Verified platform facts

They live next to the topic they affect: models and Strands in `agent-core.md`, MCP SDK in `tools.md`,
Slack in `slack.md`, Python support and Terraform in `infra.md`.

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
docs/            # hours.md, phase-plan.md, decisions/ (ADRs), setup guide
.claude/rules/   # topic rules for Claude Code (see the table at the top)
.claude/skills/  # Claude Code dev skills (ponytail, ponytail-review), vendored, MIT
```

## 9. Phase plan

Thesis defense: **August 2027**. Steps, scope and status: `docs/phase-plan.md`.

1. Local MVP · 2. Local evaluation · 3. Cloud · 4. Slack · 5. Real integrations · 6. Final evaluation
