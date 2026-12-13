# ADR-0002: Workers as tools, parallel fan-out, deterministic control loop

- **Status:** superseded by [ADR-0003](0003-single-agent-plus-verifier.md) (2026-12-06)
- **Date:** 2026-12-05

## Context

The orchestrator must decide the scope per request: a full diagnosis dispatches all workers in
parallel; a point question dispatches only one; a follow-up reuses the thread context. The verifier
must never see the orchestrator's reasoning, and the number of investigation rounds is capped at 2.

Strands Agents offers several multi-agent patterns (verified 2026-12-05, strandsagents.com):

| Pattern | Behaviour | Fit |
|---|---|---|
| Agents as tools | Orchestrator calls sub-agents as tools; it picks which ones at runtime | Dynamic scope ✔ |
| Graph | Deterministic DAG; independent nodes run concurrently | Fixed scope; poor fit for point questions |
| Swarm | Agents hand off to each other; they choose the order | Hard to bound and audit |
| Workflow | Predefined task dependencies | Fixed scope |

Strands' **`ConcurrentToolExecutor` is the default tool executor**: all tool calls the model emits in
one turn run concurrently (per-tool event order preserved; cross-tool events may interleave).

## Decision

1. **Workers are exposed to the orchestrator as tools** (one tool per worker). When the orchestrator
   emits several worker calls in one turn, they run in parallel through `ConcurrentToolExecutor`.
   Its prompt tells it to dispatch all needed workers in a single turn.
2. **Each worker is its own Strands `Agent`** with only its own MCP tools and skills, a fresh context
   per call, and a structured `WorkerFinding` as output.
3. **The control flow lives in deterministic Python code (the pipeline):** round counter (max 2),
   Pydantic validation of the diagnosis, the verifier gate, and the cost cap. The agent does not
   decide whether to skip verification or exceed the round limit.
4. **The verifier is a separate `Agent` invoked by the pipeline** with only the diagnosis and the
   cited evidence, never the orchestrator's messages.

## Consequences

- Parallelism depends on the orchestrator emitting the calls in one turn. The metrics record the
  turn in which each worker started, so sequential dispatch can be detected and measured.
- If this proves unreliable in pilots, the full-diagnosis path can switch to an explicit fan-out
  (e.g. `asyncio.gather` over the workers, or a Strands Graph), without touching workers or verifier.

## Sources (consulted 2026-12-05)

- Strands, multi-agent patterns — graph workflows: https://strandsagents.com/docs/learning/multi-agent-patterns-graph-workflows/
- Strands, tool executors (`ConcurrentToolExecutor`): https://strandsagents.com/docs/user-guide/concepts/tools/executors/
- AWS Open Source Blog, Strands Agents 1.0 multi-agent orchestration: https://aws.amazon.com/blogs/opensource/introducing-strands-agents-1-0-production-ready-multi-agent-orchestration-made-simple
- AWS Builder Center, multi-agent patterns in Strands (secondary): https://builder.aws.com/content/3Ecodd9aFqsG1SAkQKmqZ2KxPiP/5-multi-agent-patterns-in-strands-agents-which-one-and-when
