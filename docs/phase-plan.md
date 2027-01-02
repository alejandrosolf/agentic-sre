# Phase plan

Approved 2026-12-05; revised 2026-12-06, 2026-12-12, 2026-12-13, 2026-12-16, 2026-12-28 and
2027-01-02.
Mark each step as done here when its PR is merged. Section numbers (§) refer to CLAUDE.md.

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
     ADR-0010: no AWS-only required fields (external cases fit), `key_sources`, a `split`
     (`development` | `held_out`) and a reference solution per task. ADR-0004 (2027-01-02): the
     files of a task, with the answer apart in `expected.yaml`; seeded generator for logs and metrics.
   - 1.2 Four local MCP servers serving scenario 1, with tests. ADR-0004 (2027-01-02): filters, plain
     word search and capped results; every snippet of the reference solution must appear in the
     real output of the tools.
   - 1.3 Vertical slice: the agent end-to-end with the `logs_metrics` server (ports, Claude API model
     adapter, structured output, console publisher, per-run metrics, cost cap, auto-grader, CLI).
     ADR-0009: Strands OTel export (on when `OTEL_EXPORTER_OTLP_ENDPOINT` is set), the
     `agentic_sre.run` span and the attributes that exist by then, `infra/local/` (`otel-lgtm`),
     first operational dashboard in `infra/grafana/` (layout in ADR-0009 §5), local data kept one
     year in a volume, cost per model call. Closes with 1–2 approved pilot runs on
     scenario 1 using Sonnet 5.6. ADR-0006 (2026-12-28): the structured output model set on the agent
     from the start, `NullConversationManager`, the `model_info` override and
     `schema_enforcement_failed` handling.
   - 1.4 Full core: remaining MCP servers, skills, verifier (+ toggle), round loop, local session
     memory **file-backed** (`runs/sessions/<id>.json`, because each CLI call is a new process),
     request classification by the agent itself (`Diagnosis` | `PointAnswer`), CLI `--session`.
     ADR-0007: `recommended_fix` (diff) in the diagnosis when it applies, verifier checks on it, the
     `github` replay MCP server, the simulated PR flow behind the `open_pr` gate (CLI request
     "open the PR" with `--session`), scenario 1 `expected_fix.diff` and demo repo snapshot.
     ADR-0009: verifier, round, citation-check, skill and `inconclusive` attributes, and their
     dashboard panels. ADR-0008 (2027-01-02): a root cause must cite evidence of the current incident.
2. **Local evaluation:** scenarios 2–5 (each with its expected fix or "no PR"), 12 variants and
   3 controls, the RCAEval converter + seeded selection (ADR-0010), injection variants (including
   ADR-0007 tests a and c), eval runner (all tasks × 3 + 10 follow-ups) with fix grading, round-1
   grading, Wilson intervals, pass^3, process metrics and the generated results report, the
   automatic regression suite on PRs with its baseline and gate (ADR-0010 §11), pilots on the
   development tasks only + transcript review
   (`eval/error-analysis.md`), set cost threshold.
3. **Cloud (every apply approved as in §1):** Terraform for MCP servers on Runtime as Gateway targets,
   Gateway created **with semantic search enabled**, Cedar read-only policy, short-term Memory, agent
   Runtime, Observability (ADR-0009: ADOT, Transaction Search, spans in the Runtime log group,
   content redaction, Grafana Cloud export with its own Terraform stack `envs/grafana`,
   `agentic_sre.policy.denied`, CloudWatch retention decision); AgentCore adapters.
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
