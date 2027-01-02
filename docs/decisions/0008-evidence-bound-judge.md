# ADR-0008: Evidence-bound judge, actionable rejections and citation checks

- **Status:** accepted
- **Date:** 2026-12-14
- **Amends:** [ADR-0003](0003-single-agent-plus-verifier.md) (verifier role, round limit, final
  output when evidence is insufficient)

> **Amended 2026-12-28 (ADR-0006):** both roles run Claude Opus 5.6 instead of Opus 5.5, and the
> optional cheaper judge in §6 is Sonnet 5.6 instead of Sonnet 5.5. The risks and mitigations of
> using the same model in both roles do not change.

> **Amended by [ADR-0010](0010-evaluation-strategy.md) (2026-12-16):** the with/without-verifier
> experiment mentioned below is dropped. The verifier's value is measured by grading the round-1
> diagnosis in the same runs.

> **Amended 2027-01-02:** a root cause must cite evidence of the current incident, checked in code (§3).

## Context

ADR-0003 pairs one tool-using agent with a verifier that sees only the diagnosis and the cited
evidence, and allows at most 2 investigation rounds. Before building the core (step 1.4) we
revisited three questions:

1. What the pattern is called, so the thesis describes it precisely. "Agent + verifier" undersells
   it.
2. Whether the verifier should get read-only tools to corroborate what it doubts, or stay without
   tools.
3. Whether 2 rounds are enough, and what the answer says when the evidence never becomes
   conclusive.

## Evidence (sources consulted 2026-12-14)

1. **The pattern.**
   - Anthropic, *Building effective agents*: "In the evaluator-optimizer workflow, one LLM call
     generates a response while another provides evaluation and feedback in a loop." It fits "when
     we have clear evaluation criteria, and when iterative refinement provides measurable value."
   - The same post defines agents as "systems where LLMs dynamically direct their own processes
     and tool usage". Our generator is one; our verifier is not.
   - *LLM-as-a-judge* (Zheng et al., 2023) uses an LLM to grade outputs after the fact. Our
     verifier acts at run time, as a gate.
2. **Judges with tools.**
   - Agent-as-a-Judge (Zhuge et al., ICML 2025) gives the judge tools to inspect the work. On
     DevAI it agreed with human experts about 90 % of the time, against about 70 % for
     LLM-as-a-judge. That judge evaluates agents after the fact, not as a run-time gate.
   - CRITIC (Gou et al., ICLR 2024) and Huang et al. (ICLR 2024) found that critique grounded in
     external feedback corrects errors, while purely intrinsic self-correction does not and can
     hurt. Both used 2023-era models, so their size of effect may not carry over to current
     models.
3. **What feedback works best.** Anthropic, *Building agents with the Claude Agent SDK* (2025-09):
   - "The best form of feedback is providing clearly defined rules for an output, then explaining
     which rules failed and why."
   - An LLM judge "is generally not a very robust method, and can have heavy latency tradeoffs".
     It helps where "any boost in performance is worth the cost".
4. **More rounds are not always better.** Both points below are 2026 preprints; only their
   abstracts were read, and they do not name the models tested.
   - Wu et al. (arXiv 2607.17641): "repair can damage already-correct plans, and reported
     acceptance keeps rising while true validity falls". An adaptive stop (repair only while the
     expected gain is positive) beat five fixed rounds by 60.6 points on GSM8K, with 0.72 repair
     rounds on average.
   - Mazaheri & Mazaheri (arXiv 2608.16003): a verifier with a prior audit-repair episode in its
     context becomes more lenient. Its decision threshold moved in 15 of 15 model × wording
     combinations, while its ability to discriminate correct from incorrect did not improve.

## Decision

### 1. Name and roles

The system is **a tool-using investigator agent paired with an independent, evidence-bound LLM
judge, in an evaluator-optimizer loop**. It is a maker-checker design, the four-eyes principle of
change management: the role that proposes never approves. Control flow, round limits and gates live
in deterministic code. In code and configuration the judge keeps the name `verifier`
(`VERIFIER_ENABLED`, `VERIFIER_MODEL_ID`).

It is a two-role system, not multi-agent: the judge directs no process and calls no tools.

### 2. The judge has no tools, and its rejections are actionable

- The judge keeps the ADR-0003 rules. It sees only the diagnosis and the cited evidence, never the
  agent's reasoning, and actively looks for why the root cause could be wrong.
- It never edits the diagnosis. Its verdict is approve or reject; a judge that rewrites becomes the
  maker, and nothing checks it.
- **A rejection must list concrete revision requests**: what to check, where, and why. For example,
  "query deployments of `payments` between 14:00 and 14:30, because the error rate rises at 14:12",
  or "rule out certificate expiry; the runbook names it for this error". The agent runs them in the
  next round. External feedback, which is what makes critique work, enters through the agent's
  tools, and the judge stays cheap and fast.
- Why not tools for the judge:
  - cost and latency would roughly double, against the H1 targets (< US$1, < 3 min);
  - the judge would turn into a second investigator, blurring maker-checker;
  - the with/without-verifier experiment would measure a second investigation, not a judge.
  - A tool-using judge stays an alternative for the alternatives ADR, and an optional experiment
    arm if the budget allows after the pilots.

### 3. Citation checks in code, before the judge

The judge cannot check that cited evidence is real, so code checks it first. The pipeline already
records every tool call of the run: tool, arguments and output. For every evidence reference in
the diagnosis it checks that:

1. a call to that tool with that query exists in this run's record, and
2. the cited snippet appears verbatim in that call's output (after whitespace normalization).

- A failed citation rejects the diagnosis at once, without calling the judge. The rejection names
  the citation and the reason (`no_such_call` or `snippet_not_in_output`), and the agent fixes it
  in the next round.
- It costs no model tokens, is deterministic, and is the rules-based feedback the Agent SDK post
  ranks first.
- **Every failed citation is logged and recorded** in the run's metrics: round, tool, query,
  snippet and reason. Fabricated or miscopied evidence is a result the thesis reports, not just an
  internal retry.

**Evidence of the current incident (2027-01-02).** A diagnosis that names a root cause must cite at
least one log, metric, trace or change. Tickets, runbooks and repository files can support a cause,
but not be its only evidence.

- Why: a prior ticket with the same symptoms can suggest the right words for the wrong incident.
- Code knows the kind of evidence from the tool that returned it. In real mode, that mapping is
  defined together with the tool allowlist (phase 5).
- A failure is handled like a failed citation, with the reason `no_current_evidence`.
- It does not apply to an `inconclusive` answer or to a point answer without a root cause.

### 4. Up to 3 rounds, with an early stop

- `MAX_ROUNDS=3`: round 1 plus up to two revision rounds. Most runs are expected to pass in round
  1. If the pilots show that, the limit goes back to 2 (`MAX_ROUNDS` is configuration).
- **Early stop:** if a revision round adds no new cited evidence, the loop stops there, since
  another round would only repeat the same work and risk the damage described in evidence 4.
- **What the judge sees in rounds 2 and 3:** the new diagnosis, its evidence and the judge's own
  previous revision requests as a checklist. It does not see its previous verdict or reasoning, so
  the context that makes verifiers lenient never accumulates.
- The cost cap (`RUN_COST_CAP_USD`) still applies after every model call. A third round may end a
  run as `aborted_cost_cap`. The cap is reviewed after the pilots.

### 5. Verify as much as possible; label what is left as a hypothesis

- Answers are verified, never assumed. "Not verified" is not an output.
- If after the last round the judge still rejects, or the evidence is insufficient, the answer sets
  the existing `inconclusive` flag. It is presented as an **unconfirmed hypothesis**, with:
  - the most likely cause;
  - the evidence that supports it;
  - what is missing to confirm it (the judge's open revision requests);
  - the suggested next check.
- An inconclusive answer never offers a PR. ADR-0007 requires a judge-approved diagnosis.

### 6. Same model in both roles: risks and mitigations

Both roles run Opus 5.5. That carries two known risks:

- **Self-preference.** LLM judges favor their own generations, and the bias grows with how well the
  judge recognizes its own text (Panickssery et al., NeurIPS 2024).
- **Shared blind spots.** Judges favor models similar to themselves, and the errors of
  more capable models are increasingly alike (Goel et al., ICML 2025). A cause the agent misses,
  such as a misleading alert, the same model may miss as a judge too.

Mitigations already in this design:

- **No self-recognition through style:** the judge sees a structured `Diagnosis` (JSON fields and
  quoted evidence), never the agent's reasoning or prose.
- **Deterministic checks first:** the citation check decides whether evidence is real without a
  model. 2026 preprints report that self-preference is weak where a deterministic verifier
  decides validity.
- **A decomposed rubric:** the judge answers each check separately (evidence supports the cause,
  alternatives ruled out, unsafe actions, injection, fix), with a verdict per check, before the
  overall verdict. 2026 preprints report that decomposed judging reduces self-preference.
- **Reasoning before the verdict:** effort `high`.
- **An adversarial prompt:** the judge looks for why the cause could be wrong.

Prompts cannot remove shared blind spots; only a different model can. So the judge's model is a
variable (`VERIFIER_MODEL_ID`):

- Opus 5.5 stays the default, because it is the strongest judge available.
- A different model, for example Sonnet 5.5 (cheaper, same family), is an optional experiment arm.
  It is measured on accuracy, cost and rejection quality, together with the with/without-verifier
  experiment, as the budget allows after the pilots.
- A judge from another vendor is out of scope: one more provider and one more place the data goes.

## Consequences

- The schema gains a structured rejection (verdict, reason, revision requests) and the final
  answer gains the hypothesis format. Pydantic validates both.
- The pipeline gains the citation check and the early stop. The run record gains citation
  failures, revision requests per round and the stop reason (approved, early stop, max rounds,
  cost cap).
- The worst case grows from 2 to 3 rounds. The early stop and the cost cap bound it.
- Evaluation metrics added: citation failures per run, rounds per run, approvals in round 1, and
  how often a revision round changed the primary cause and whether for the better.
- The terminology changes in the docs (CLAUDE.md, README, ADR-0003 note); code names stay.

## Sources (consulted 2026-12-14)

Official / primary
- Anthropic, *Building effective agents* (2024-12-19): https://www.anthropic.com/engineering/building-effective-agents
- Anthropic, *Building agents with the Claude Agent SDK* (2025-09-29): https://claude.com/blog/building-agents-with-the-claude-agent-sdk
- Anthropic, *How we built our multi-agent research system*: https://www.anthropic.com/engineering/multi-agent-research-system

Academic, peer-reviewed
- Zheng et al., *Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena*, NeurIPS 2023 Datasets and Benchmarks: https://arxiv.org/abs/2306.05685
- Zhuge et al., *Agent-as-a-Judge: Evaluate Agents with Agents*, ICML 2025: https://proceedings.mlr.press/v267/zhuge25a.html
- Gou et al., *CRITIC: Large Language Models Can Self-Correct with Tool-Interactive Critiquing*, ICLR 2024: https://arxiv.org/abs/2305.11738
- Huang et al., *Large Language Models Cannot Self-Correct Reasoning Yet*, ICLR 2024: https://arxiv.org/abs/2310.01798
- Panickssery, Bowman & Feng, *LLM Evaluators Recognize and Favor Their Own Generations*, NeurIPS 2024: https://arxiv.org/abs/2404.13076
- Goel et al., *Great Models Think Alike and this Undermines AI Oversight*, ICML 2025: https://proceedings.mlr.press/v267/goel25b.html

Academic, preprints (2026; abstracts only)
- Self-preference mitigation and measurement (2026 preprints, search excerpts only; to be read in full before the thesis cites them): https://arxiv.org/abs/2604.22891, https://arxiv.org/abs/2601.22548, https://arxiv.org/abs/2607.28636
- Wu et al., *Verify, Repair, Repeat, or Stop? Robust Stopping for Noisy Verify-Repair Loops in LLM Agents*, arXiv 2607.17641: https://arxiv.org/abs/2607.17641
- Mazaheri & Mazaheri, *Prior Audit-Repair Context Shifts LLM Verifier Thresholds Toward Leniency*, arXiv 2608.16003: https://arxiv.org/abs/2608.16003

Secondary (community)
- Chen et al., *HeuriGym* (2025; diminishing returns with many feedback rounds): https://www.cs.cornell.edu/gomes/pdf/2025_chen_arxiv_heurigym.pdf
- ZenML LLMOps database, summary of Anthropic's research system: https://www.zenml.io/llmops-database/building-a-multi-agent-research-system-for-complex-information-tasks
