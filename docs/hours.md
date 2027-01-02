# Development hours log

Used for the build-vs-buy TCO analysis. Log every session; one row per session.
Categories: `design`, `dev`, `test`, `infra`, `eval`, `docs`, `ops/maintenance`.

| Date | Phase / step | Category | Hours | Notes |
|---|---|---|---|---|
| 2026-12-05 | 1.0 – Foundations | design, dev | 1.5 | Requirements review, CLAUDE.md, phase plan, repo setup, CI, ADRs |
| 2026-12-06 | 1.x – Redesign | design, docs | 0.5 | Single agent + verifier: ADR-0003, CLAUDE.md, revised plan for 1.3–1.4 (PR #2) |
| 2026-12-06 | 5 – Real integrations (planning) | design, docs | 0.5 | ADR-0004: replay/real tool modes, official MCP servers, Slack token decision (PR #4) |
| 2026-12-13 | 1.0b – Walking skeleton (setup) | design, infra, docs | 3.0 | ADR-0005, dev skills, AWS CLI login, Bedrock model-access investigation, Claude API + WIF setup, ADR-0006 (PR #6) |
| 2026-12-14 | 1.0b – Walking skeleton (build) | design, dev, test, infra, docs | 2.0 | ADR-0007 (PR #7), Claude Console workspace, Runtime entrypoint, Slack bridge, packaging, unit tests, Terraform bootstrap + dev stack, setup guide (PR #6) |
| 2026-12-14 | 1.0b – Walking skeleton (deploy) | infra, dev, test, docs | 1.5 | Federation rule, Terraform deploy and fixes, "Thinking…" message, end-to-end test and results (PR #6) |
| 2026-12-14 | 1.x – Judge design | design, docs | 1.0 | Pattern terminology, judge with vs without tools, rounds and stopping, citation checks, same-model risk, research; ADR-0008 |
| 2026-12-16 | 1.x – Observability design | design, docs | 0.5 | Strands OTel, AgentCore Observability, Grafana research; ADR-0009 (PR #9) |
| 2026-12-16 | 2 – Evaluation strategy (planning) | design, eval, docs | 1.0 | Anthropic agent-evals guidance, public RCA benchmark survey, RCAEval dataset checks, ADR-0010; repo layout cleanup (PR #10) |
| 2026-12-20 | 1.0c – CI plan/apply | infra, dev, test, docs | 1.0 | GitHub OIDC roles, plan/apply/destroy workflows, Slack secrets out of Terraform state, signing-secret reload, reproducible zips (PR #11) |
| 2026-12-20 | 1.0b – Walking skeleton (Slack answer) | design, dev, test, ops/maintenance, docs | 1.0 | Slack secret rotation and app scopes cleanup, answer as a second thread reply with a footer, Slack block checks (PR #12) |
| 2026-12-28 | 1.x – Opus 5.6 and docs | design, dev, test, docs | 1.0 | Opus 5.6 migration and live checks, unfinished answers never shown, model freeze (PR #13); stale docs cleanup (PR #14); CLAUDE.md split into topic rules (PR #15) |
| 2026-12-28 | 2 – Evaluation strategy (regression) | design, eval, docs | 1.0 | README layout and docs-in-the-same-PR rule (PR #16); development/held-out split and automatic regression suite in ADR-0010 (PR #17) |

## Totals per phase

| Phase | Hours |
|---|---|
| 1 – Local MVP (steps 1.0–1.4) | 13.0 |
| 2 – Local evaluation | 2.0 |
| 3 – Cloud (AgentCore) | |
| 4 – Slack | |
| 5 – Real integrations | 0.5 |
| 6 – Final evaluation + TCO | |
| **Total** | **15.5** |

## Monthly costs

Amounts in the currency of each bill. AWS before credits is the figure the TCO needs;
usage inside the AWS Free Tier counts as zero in both columns.

| Month | AWS before credits | AWS after credits (charged) | Claude API | Notes |
|---|---|---|---|---|
| 2026-12 | MXN 0.46 | MXN 0.46 | US$0.19 | Walking skeleton (no tools, no verifier) and Opus 5.6 migration checks. No AWS credits applied |
