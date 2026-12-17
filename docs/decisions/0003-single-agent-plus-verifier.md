# ADR-0003: Single agent + verifier (supersedes ADR-0002)

- **Status:** accepted
- **Date:** 2026-12-06
- **Supersedes:** [ADR-0002](0002-agents-as-tools-with-parallel-fanout.md)
- **Amended by:** [ADR-0007](0007-propose-never-apply-pr-remediation.md) (2026-12-13): new request
  type `open_pr`, optional `recommended_fix` in the diagnosis, and the verifier also reviews the fix.
  The PR is opened by pipeline code, never by the model.
- **Amended by:** [ADR-0008](0008-evidence-bound-judge.md) (2026-12-14): the verifier is an
  evidence-bound LLM judge without tools whose rejections carry concrete revision requests; a
  citation check in code runs before it; up to 3 rounds with an early stop; insufficient evidence
  is reported as an unconfirmed hypothesis (`inconclusive`).
- **Amended by:** [ADR-0010](0010-evaluation-strategy.md) (2026-12-16): the with/without-verifier
  experiment is dropped; the verifier's value is measured by grading the round-1 diagnosis in
  the same runs.

## Context

ADR-0002 chose an orchestrator–workers architecture: an Opus orchestrator dispatching three Sonnet
workers (telemetry, changes, knowledge) in parallel, each scoped to its own MCP servers and skills,
plus an Opus verifier. The motivation was to keep each agent's tool and skill catalog small.

Before writing agent code we re-evaluated that choice against current guidance and against the
actual size of our problem: 5 scenarios with small synthetic datasets, 4 MCP servers and roughly
10–15 tools in total.

## Evidence (sources verified 2026-12-06)

1. **Start simple.** Anthropic, *Building effective agents*: "we recommend finding the simplest
   solution possible, and only increasing complexity when needed." The *When and how to use
   multi-agent systems* article: "Start with the simplest approach that works, and add complexity
   only when evidence supports it."
2. **Token cost.** The same article: multi-agent implementations "typically use 3-10x more tokens
   than single-agent approaches for equivalent tasks." Anthropic's *How we built our multi-agent
   research system* reports agents use about 4× the tokens of chat and multi-agent systems about 15×.
3. **When multi-agent pays off.** The article names three situations: when context pollution
   degrades performance, when tasks can run in parallel, and when specialization improves tool
   selection or task focus. Outside them, coordination costs usually outweigh the benefits. Our case
   does not meet them in a way that justifies the cost:
   - *Context:* one incident's data fits easily in one context window.
   - *Parallelism:* a single agent can already issue independent tool calls in parallel
     (Strands `ConcurrentToolExecutor`, the default), without splitting the reasoning.
   - *Specialization / tool selection:* see point 5.
   The research-system article adds that domains "that require all agents to share the same context
   or involve many dependencies between agents are not a good fit for multi-agent systems today."
   Incident diagnosis is such a domain: the root cause emerges from connecting signals across logs,
   metrics, deployments, tickets and runbooks.
4. **Context loss between agents.** Cognition (Walden Yan, *Don't Build Multi-Agents*, 2025-06-12):
   "Share context, and share full agent traces, not just individual messages" and "Actions carry
   implicit decisions, and conflicting decisions carry bad results." Parallel sub-agents that do not
   see each other's context make conflicting assumptions; diagnosing an incident needs one coherent
   line of reasoning.
5. **"Too many tools" is solved by on-demand loading, not more agents.** Anthropic's tool search
   documentation: "Claude's ability to pick the right tool degrades once you exceed 30–50 available
   tools." Tool search and skills (progressive disclosure) load definitions on demand. With ~10–15
   tools we are well below the degradation threshold.
6. **Maintainability.** One agent plus a verifier is easier for an in-house SRE team to build,
   debug and maintain, which directly supports the thesis's build-vs-buy viability question.

## Decision

```
Alert / @mention
  → Agent (Opus): classify request → full_diagnosis | point_question | follow_up
       uses ALL MCP tools (logs_metrics, changes, tickets, runbooks) + ALL skills
       independent tool calls in one turn run in parallel (ConcurrentToolExecutor)
  → Pydantic schema validation (deterministic, in code)
  → Verifier (Opus): every root-cause diagnosis; point answers without root cause skip it
       on rejection → agent does another round (MAX 2 investigation rounds)
  → Answer in the Slack thread
```

- One Strands `Agent` named **`agent`** investigates, reasons and writes the diagnosis with cited
  evidence (tool, query, snippet). There is no orchestrator and there are no workers.
- The **verifier is unchanged**: it receives only the diagnosis and the cited evidence, never the
  agent's reasoning; it actively looks for why the root cause could be wrong; it checks evidence
  support, unsafe actions and signs of injected instructions.
- **Control flow stays in deterministic code:** round counter (max 2), Pydantic validation,
  verifier gate, cost cap.
- **The verifier can be disabled** (`VERIFIER_ENABLED=false`) for an optional experiment: run the
  15 evaluation runs with and without it and measure whether it adds accuracy for its cost.
- Models per role via `AGENT_MODEL_ID` and `VERIFIER_MODEL_ID`; both Opus for evaluation, Sonnet
  allowed in development.
- The 4 MCP servers stay. Least privilege now comes from the servers exposing only read-only tools
  and from the AgentCore Cedar policy enforcing read-only on every call, not from per-worker scoping.

## Criterion for revisiting multi-agent

Revisit only with evidence, in this order:

1. If the tool catalog grows beyond ~30 tools, or one incident's data no longer fits comfortably in
   a single context, **first try on-demand tool loading**:
   - Anthropic Tool Search. Constraint verified 2026-12-06: on Amazon Bedrock it is available
     through the InvokeModel API, **not the Converse API**, which Strands' `BedrockModel` uses; it
     would need a different model adapter.
   - AgentCore Gateway semantic tool search (has a Strands integration plugin). It must be enabled
     **when the gateway is created**; it cannot be turned on afterwards.
   - Skills for procedural knowledge (progressive disclosure).
2. Move to multi-agent only if on-demand loading is not enough, and measure tokens, accuracy and
   latency against this single-agent baseline.

## Consequences

- Fewer tokens and less coordination code; one trace to debug per run.
- The agent sees raw tool output, so per-run input tokens on Opus go up compared with workers
  digesting data first. Prompt caching (stable system prompt + tool list) is the main mitigation;
  the per-run cost cap is raised accordingly (see `.env.example`).
- Multi-agent architecture is out of scope for the thesis and recorded as future work.
- "Tool calls per worker" metrics become "tool calls per MCP server".

## Sources

- Anthropic, *Building effective agents*: https://www.anthropic.com/engineering/building-effective-agents
- Anthropic, *When and how to use multi-agent systems*: https://claude.com/resources/articles/building-multi-agent-systems-when-and-how-to-use-them
- Anthropic, *How we built our multi-agent research system*: https://www.anthropic.com/engineering/multi-agent-research-system
- Cognition, *Don't Build Multi-Agents*: https://cognition.com/blog/dont-build-multi-agents
- Anthropic, *Tool search tool*: https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-search-tool
- AWS, *AgentCore Gateway semantic search*: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-using-mcp-semantic-search.html
