# agentic-sre

AI incident response for AWS on Amazon Bedrock AgentCore. A single Claude agent (Strands Agents,
Claude Opus 5.5 through the Claude API)
investigates through MCP tools, an independent verifier challenges its root-cause diagnosis, and
every step is posted in a Slack thread. **Propose, never apply:** it diagnoses and recommends, and
can propose a fix as a pull request for a person to review and merge, but it never applies a change.

Thesis artifact for the MSc in Computer Science (UAG). Research question: can an SRE team build
this in-house, with acceptable accuracy, total cost and effort, as an alternative to buying a
commercial product?

> **Status:** early development (phase 1, local MVP). All data is synthetic, including the data
> seeded into real services.

## How it works

```
Slack alert or @mention
  → Agent (Claude Opus): classifies the request (full diagnosis, point question or follow-up)
       and investigates with all read MCP tools (logs/metrics, changes, tickets, runbooks, infra
       repo) and skills; independent tool calls run in parallel
  → Schema validation and citation check (deterministic): every cited snippet must appear in a
       tool output of this run
  → Verifier, an LLM judge without tools (Claude Opus): sees only the diagnosis and its cited
       evidence and challenges it; on rejection it asks for concrete checks and the agent
       investigates again (at most 3 rounds); evidence that stays insufficient is reported as an
       unconfirmed hypothesis
  → Answer in the Slack thread, with the proposed fix as a diff when one applies
  → "@agent open the PR": the pipeline opens a pull request with the approved fix in a separate
       demo infrastructure repo; a person reviews and merges it
```

- **Ports and adapters:** the agent core runs without Slack or AgentCore. Locally it uses a CLI,
  local MCP servers and the Claude API directly; in the cloud it uses AgentCore Runtime, Gateway,
  Memory and Slack.
- **Model provider:** Claude Opus 5.5 through the Claude API, with no stored key in the cloud (the
  Runtime authenticates with workload identity federation). Amazon Bedrock is a fallback adapter,
  because Bedrock gates frontier Claude models per account; see
  [ADR-0006](docs/decisions/0006-model-provider-claude-api.md).
- **Two tool modes** (`TOOLS_MODE`), same agent and verifier
  ([ADR-0004](docs/decisions/0004-replay-and-real-tool-modes.md)):
  - `replay`: our own MCP servers replay pre-recorded synthetic data per scenario, with a simulated
    clock, so evaluation runs are reproducible while the agent still reasons and calls tools for real.
  - `real`: official MCP servers (AWS CloudWatch, Atlassian Jira/Confluence, Slack) against real
    services, with each scenario seeded into them. Used for the demo and to show tools are swappable.
- **Propose, never apply, enforced in layers**
  ([ADR-0007](docs/decisions/0007-propose-never-apply-pr-remediation.md)):
  - The only write is opening a pull request in one demo repository. Pipeline code does it, never
    the model, and only when a person asks in the thread after the verifier approved the
    diagnosis.
  - Every other tool is read-only (allowlist). An AgentCore Policy (Cedar) denies any other call.
  - A GitHub App with minimal permissions and branch protection on `main` make merging require a
    person.
  - All other credentials carry read-only permissions and scopes.
- **Why a single agent:** for this problem size, one agent with on-demand skills is cheaper and keeps
  the reasoning coherent; see [ADR-0003](docs/decisions/0003-single-agent-plus-verifier.md).

Design decisions: [CLAUDE.md](CLAUDE.md) and [docs/decisions/](docs/decisions/).

## Repository layout

```
src/agentic_sre/
  core/          # ports, schemas, agent, verifier, pipeline, metrics
  adapters/      # Claude API, Bedrock, MCP, AgentCore, Slack and console implementations of the ports
  entrypoints/   # CLI, AgentCore Runtime app, Slack bridge (Lambda)
  mcp_servers/   # replay engine + logs_metrics, changes, tickets, runbooks, github servers
skills/          # diagnostic procedures, one <skill-name>/SKILL.md per skill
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
uv run pytest                 # tests (skips tests that call a real model)
uv run pytest -m live_model   # tests that call a real model (cost money)
```

Copy `.env.example` to `.env` and fill in your AWS profile, model IDs and Claude API key before
running anything against a real model. Never commit credentials.

## License

[MIT](LICENSE)
