# agentic-sre

Multi-agent AI for cloud incident response on Amazon Bedrock AgentCore. An orchestrator and
specialized workers (Strands Agents + Claude) investigate through MCP tools and post every step in a
Slack thread. **Read-only by design:** it diagnoses and recommends, and never executes remediation.

Thesis artifact for the MSc in Computer Science (UAG). Research question: can an SRE team build
this in-house, with acceptable accuracy, total cost and effort, as an alternative to buying a
commercial product?

> **Status:** early development (phase 1, local MVP). All data is synthetic.

## How it works

```
Slack alert or @mention
  → Orchestrator (Claude Opus): classifies the request, forms hypotheses, picks workers
  → Workers in parallel (Claude Sonnet), each with only its own MCP tools and skills
       Telemetry (logs, metrics) · Changes (deployments) · Knowledge (tickets, runbooks)
  → Orchestrator synthesizes (at most 2 investigation rounds)
  → Schema validation (Pydantic, deterministic)
  → Verifier (Claude Opus): challenges every root-cause diagnosis
  → Answer in the Slack thread
```

- **Ports and adapters:** the agent core runs without Slack or AgentCore. Locally it uses a CLI,
  local MCP servers and Bedrock directly; in the cloud it uses AgentCore Runtime, Gateway, Memory and
  Slack.
- **Reproducible scenarios:** the MCP servers replay pre-recorded synthetic data per scenario,
  with a simulated clock, while the agents still reason and call tools for real.

Design decisions: [CLAUDE.md](CLAUDE.md) and [docs/decisions/](docs/decisions/).

## Repository layout

```
src/agentic_sre/
  core/          # ports, schemas, orchestrator, workers, verifier, pipeline, metrics
  adapters/      # Bedrock, MCP, AgentCore, Slack and console implementations of the ports
  entrypoints/   # CLI, AgentCore Runtime app, Slack bridge (Lambda)
  mcp_servers/   # replay engine + logs_metrics, changes, tickets, runbooks servers
skills/          # SKILL.md diagnostic procedures, per worker
scenarios/       # synthetic incident scenarios and expected answers
eval/            # evaluation runner, grader, rubric, results
tests/           # unit, MCP, security and simulation tests
infra/terraform/ # AWS infrastructure
docs/            # ADRs, hours log
```

## Development

Requirements: [uv](https://docs.astral.sh/uv/) (it installs Python 3.14 automatically).

```bash
uv sync                    # create the environment
uv run ruff check .        # lint
uv run ruff format .       # format
uv run pytest              # tests (skips Bedrock tests)
uv run pytest -m bedrock   # tests that call Bedrock (cost money)
```

Copy `.env.example` to `.env` and fill in your AWS profile and model IDs before running anything
against Bedrock. Never commit credentials.

## License

[MIT](LICENSE)
