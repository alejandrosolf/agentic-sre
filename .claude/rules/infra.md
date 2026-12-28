---
paths:
  - "infra/**"
  - ".github/workflows/**"
  - "scripts/**"
  - "pyproject.toml"
---

# Platform and infrastructure

- **AgentCore:** Runtime (hosts the agent and verifier), Gateway (exposes all MCP tools to the agent),
  Policy in Cedar (default-deny; reads allowlisted, the PR-flow writes only on the demo repo and
  `agent/*` branches; evaluates every tool call), Observability (traces, tokens, latency; ADR-0009),
  Memory **short-term only**, session = Slack thread. NO long-term memory (contaminates evaluation),
  NO Browser, NO Code Interpreter.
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
- **CI/CD:** GitHub Actions — lint, unit tests, MCP tests, scenario simulations (mocked model on
  every PR; the real model only in the regression suite, ADR-0010 §11, from phase 2).
- **Cost hygiene:** no private VPC, no NAT Gateway; short CloudWatch log retention (3 days); short
  idle timeout on Runtime sessions; spans in the Runtime log group with the same 3-day retention
  (ADR-0009); no Secrets
  Manager / ECR when a free option exists. **AWS Budget US$5/month** (account-wide, AWS-side costs):
  alert at 80 %, budget action at 100 % denying `sts:GetWebIdentityToken` and Bedrock invocation to
  the Runtime role (reversed manually). **Model spend is billed by Anthropic** and invisible to AWS
  Budgets: capped by prepaid credits and a Claude Console workspace spend limit (ADR-0006). The agent
  replies "Monthly budget limit reached." when the model call is denied or a spend limit is hit.

## Verified facts

- Python **3.14** supported by: AWS Lambda managed runtime (`python3.14`), AgentCore Runtime direct
  code deploy (`PYTHON_3_14`, deprecation 2030-06-30), `strands-agents` (1.69, classifier 3.14),
  `mcp` (2.3, classifier 3.14). `bedrock-agentcore` (1.30) declares `>=3.10` but no 3.14 classifier →
  smoke test passed on 3.14.10 → **pinned 3.14** (ADR-0001).
