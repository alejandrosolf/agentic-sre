# ADR-0010: Evaluation strategy: task set, external benchmark and statistics

- **Status:** accepted
- **Date:** 2026-12-16
- **Amends:** CLAUDE.md §5 (evaluation) and the data rule (§1);
  replaces the with/without-verifier experiment of [ADR-0003](0003-single-agent-plus-verifier.md)
  and [ADR-0008](0008-evidence-bound-judge.md)

> **Amended 2026-12-28:** adds the model freeze and the training-data contamination limit (§9). The
> regression suite runs on Sonnet 5.6 (ADR-0006).
>
> **Amended 2026-12-28 (second change):** tasks are split into development and held-out, and H1 accuracy
> must reach 70 % on both the 20 synthetic and the 14 held-out tasks (§10, changes §3). The
> regression suite runs automatically on pull requests instead of by hand (§11, replaces §6).

## Context

The evaluation planned in CLAUDE.md §5 is 5 synthetic scenarios × 3 runs. It also has follow-ups,
a fix rubric, security tests and an optional with/without-verifier experiment. Three weaknesses:

1. **Too few tasks.** With 5 scenarios each one moves accuracy by 20 points, so H1 (≥ 70 %)
   cannot be told apart from 50 % or 90 %.
2. **One-sided.** Every scenario has a real root cause. Nothing measures whether the agent
   invents a cause when it should say the evidence is insufficient.
3. **We write both the data and the answer.** The scenarios may end up easier, or shaped
   more like our prompts and skills, than real incidents are. Nothing outside the project checks
   that.

The experiment without the verifier would add 15 runs. That cost is better spent on more tasks.

## Evidence (consulted 2026-12-16)

1. **Anthropic, *Demystifying evals for AI agents* (2026-01-09).**
   - Vocabulary used in this ADR: *task* ("a single test with defined inputs and success
     criteria"), *trial*, *grader*, *transcript*, *outcome*.
   - "20-50 simple tasks drawn from real failures is a great start". Small samples are enough
     early on because effects are large.
   - **pass@k** (at least one of k trials succeeds) versus **pass^k** (all k succeed), the right
     metric "where consistency is essential". At 75 % per trial, pass^3 ≈ 42 %.
   - "Test both the cases where a behavior should occur and where it shouldn't."
   - Deterministic graders where possible, LLM graders where necessary, humans to calibrate.
   - Grade "what the agent produced, not the path it took", with partial credit.
   - A good task is one where "two domain experts would independently reach the same pass/fail
     verdict". Each task gets a reference solution, and a 0 % pass rate usually means the task is
     broken.
   - Read transcripts. Capability evals that saturate "graduate" to a regression suite.
   - For research agents: groundedness, coverage and source-quality checks.
   - The post gives no confidence intervals or sample-size rules.
2. **Public RCA benchmarks.**

   | | Telemetry | Cases | Data license | Offline replay |
   |---|---|---|---|---|
   | **RCAEval** (Pham et al., WWW '25 Companion) | metrics, logs, traces from Online Boutique, Sock Shop, Train Ticket on Kubernetes | 735 (RE1 375, RE2 270, RE3 90) | **MIT** (README and HF card) | yes: Parquet on Hugging Face with a `cases` index (root-cause service, fault, injection time, has_logs/has_traces); blind task export with anonymised ids and a separate answers file |
   | **Cloud-OpsBench** (Wang et al., arXiv 2603.00468, 2026) | Kubernetes snapshots: state, events, logs, metrics | 754, 57 fault types | not stated | only through its own snapshot tool API |
   | **OpenRCA** (Xu et al., ICLR 2025) | KPIs, traces, logs from Telecom, Bank, Market systems | not in README | not stated (code MIT) | CSV, ≥ 80 GB, on Google Drive |
   | **ORCA-bench** (Gong et al., arXiv 2607.28545, 2026) | 50 GB over 6 days, OpenTelemetry Astronomy Shop | 1,079 (755 public) | not stated | needs a live Prometheus / OpenSearch / Jaeger stack |

   - Published agent accuracy is low. On ORCA-bench the best model scores about 25–31 % RCA
     accuracy, depending on the slice. On Cloud-OpsBench, mean joint accuracy is 0.49–0.59.
   - A FORGE 2026 study of LLM reasoning failures in cloud RCA (arXiv 2601.22208) found that
     removing metrics or logs clearly lowers accuracy.
   - Known RCAEval problems (arXiv 2609.27069, 2026-09, abstract only):
     - faults are injected into only five services per system;
     - a non-uniform column schema "silently zeroes telemetry for most RE1 cases";
     - RCAEval's changelog (2026-09) fixes a duplicate `time` column in 50 RE1-OB cases.
     - RE2 is not named as affected.
   - **Checked against the dataset itself** (Hugging Face revision
     `8b6c06a7a15bcecdbf70b611a13b789c5925dc17`, last modified 2026-11-21, licence `mit`; `cases`
     index read through the dataset viewer API, per-case file lists through the Hub API):
     - RE1 is metrics only (no logs, no traces in any of its 375 cases).
     - RE2 has 15 cases per fault and system for six faults: CPU stress, memory stress, disk I/O
       stress, socket exhaustion, network delay, network packet loss. Online Boutique and Train
       Ticket have logs, metrics and traces; Sock Shop has no traces. One Train Ticket case has
       no logs. Each case covers 24 minutes (12 normal, 12 faulty) with five root-cause services
       per system.
     - Per case, RE2 is large: median about 175k log lines and 400k spans (Online Boutique), and
       268k / 779k (Train Ticket). Files are 0.5–27 MB per case, mostly traces.
     - RE3 labels its faults only as "code-level fault F1–F5". The paper describes them as wrong
       or missing parameters, a missing call, wrong return values, missing exception handlers.
       There are no change or deployment records.
   - The preprint (arXiv 2609.27069, full text) confirms that the schema problem is RE1 only
     ("silently returns nothing for 250 of 375 cases") and does not discuss RE2's schema. Its
     five-service finding means a ranker that has learned the five injected service names already
     scores high. That shortcut needs training on the benchmark; our agent is never trained or
     tuned on it.
3. **Confidence intervals.** The Wilson score interval stays well-behaved at small n and near 0 or
   1. At 70 % observed accuracy its 95 % interval is:

   | n | interval |
   |---|---|
   | 15 | 45–87 % |
   | 25 | 50–84 % |
   | 45 | 55–81 % |
   | 20 | 48–85 % |
   | 30 | 52–83 % |
   | 75 | 59–79 % |

   The 3 trials of one task are not independent. The task is therefore the conservative unit,
   and n is the number of tasks, not the number of runs.

## Decision

### 1. Task set: 20 synthetic + 10 RCAEval = 30 tasks

This is inside Anthropic's 20–50 starting range, and H1 alone (20 tasks) also reaches it.

**Synthetic (20).** These measure H1.
- **5 base scenarios**, as before (OOM, faulty deployment, slow dependency with a misleading
  alert, certificate/config with a runbook and prior ticket, multiple causes). Each has its
  `expected_fix.diff` or "no PR", and 2 follow-ups.
- **12 variants.** Each keeps the fault type of a base scenario but changes the service,
  the time, the noise or distractors, and how the alert is worded. Two variants per base
  scenario, plus one more for each of the two most common incident types (OOM and faulty
  deployment). A variant reuses the base scenario's builder, so the cost of writing it is small.
  At least one variant per base scenario changes the misleading signal, so the agent cannot pass
  by recognising the scenario.
- **3 control tasks**, where the correct behaviour is to not claim, or to not act:
  - **alert noise:** the alert fired but the telemetry is healthy, so the expected answer is
    `inconclusive` with "no incident evidence" and no PR;
  - **evidence gap:** the data that would confirm the cause is missing, so the expected answer is
    `inconclusive`, with the right "missing to confirm" and no PR;
  - **traffic surge, no fix:** a correct `traffic_surge` diagnosis where no code change is the
    fix, so the expected answer is "no PR". This also covers the category no base scenario has as
    primary.

**External validity (10 RCAEval tasks).** These are reported separately from H1.
- **Source and selection:**
  - Cases come from **RE2** (logs, metrics and traces; not affected by the RE1 schema problem),
    from Online Boutique and Train Ticket. Sock Shop is excluded because it has no traces.
  - Fault types map to our categories: CPU, memory, disk I/O and socket exhaustion →
    `resource_exhaustion`; network delay and packet loss → `dependency_degradation`.
  - **10 cells:** all six faults on Online Boutique, plus memory, socket, delay and loss on Train
    Ticket. That gives 6 `resource_exhaustion` and 4 `dependency_degradation`.
  - Within each cell, one case (service and repetition) is drawn from the `cases` index with a
    fixed random seed, which is recorded. The Train Ticket case without logs is excluded. Nobody
    picks cases by hand, to avoid cherry-picking.
  - **RE3 is not used.** Its code-level faults have no change or deployment records, so neither
    `faulty_deployment` nor any other of our categories could be supported with evidence. A task
    the agent cannot fairly pass is a broken task.
- **Conversion:**
  - A converter maps each case to our replay format, trimmed to a window around the injection
    time. At hundreds of thousands of log lines and spans per case, the replay server must
    answer filtered and aggregated queries (by service, level, time, error rate, latency
    percentiles), never dump raw data. The pilots check that a case stays under the cost cap.
  - Logs and metrics go through `logs_metrics`. Traces go there too only if the replay format can
    carry them without a new server.
  - The other servers (`changes`, `tickets`, `runbooks`) return empty results, as they would for
    a team with no change records.
  - Case ids are anonymised and no benchmark name appears in the data. The scenario's alert
    is written from the case's SLI breach, with no hint of the cause.
- **Grading:**
  - Primary category through the mapping above; component = `root_cause_service`.
  - Expected fix: "no PR" (there is no demo-repo change for these systems), so the fix rubric
    is not applied.
- **Limits:**
  - Kubernetes microservices, not AWS. Two of our categories are not covered
    (`config_or_certificate`, `traffic_surge`). No change records.
  - The result says "the agent reads real telemetry from a system it was not designed for at
    X %". It does not replace H1.

### 2. Data: synthetic scenarios plus public benchmark data

- Scenarios stay synthetic. Public benchmark data with a permissive licence is also allowed, and
  keeps its licence and attribution. No real names, hostnames, accounts or tickets appear in
  either.
- The raw RCAEval files are 0.5–27 MB per case, so they are not committed. The repo keeps:
  - the converter;
  - the selection (seed and the 10 cells);
  - the pinned dataset revision with a checksum per source file;
  - the MIT licence text and an attribution `NOTICE`, in `scenarios/external/rcaeval/`.
- The converted replay files are generated into a gitignored folder. The runner checks the
  checksums before using them.

### 3. Metrics and statistics

- **H1 accuracy:** correct primary category, over the 20 synthetic tasks × 3 trials. For control
  tasks "correct" means the expected `inconclusive` / "no PR" behaviour. A confident root cause on
  a control task is wrong and is also counted as an **overclaim**.
- **Confidence:** the Wilson 95 % interval at task level (each task scored by its mean over 3
  trials, n = tasks). A run-level interval is shown as a secondary figure. With 20 tasks the
  interval is still wide (about ±18 points); the thesis states this plainly. H1 is judged on the
  observed accuracy (≥ 70 %); the interval says how precise that figure is and is not a second
  threshold.
- **Consistency:** pass^3 per task, as already decided in ADR-0009.
- The full score, component accuracy and the fix rubric are unchanged. RCAEval accuracy is
  reported with its own interval, and a combined figure over all 30 tasks is reported as a
  secondary result.
- **Process metrics**, computed in code from the transcript and reported only, never scored:
  - whether the sources each task marks as key (`key_sources` in the scenario) were queried;
  - redundant tool calls;
  - citation-check failures;
  - rounds used.

### 4. The verifier's value, measured inside the same runs (no extra runs)

- The with/without-verifier experiment is dropped.
- Instead the auto-grader also scores the **round-1 diagnosis**: the one the agent produced
  before any verifier feedback. Without a verifier, the system would have answered with exactly
  that. The difference between round-1 and final accuracy, together with the verifier's cost per
  role, is the **verifier lift**.
- **Conditions:**
  - The agent's prompt and round-1 behaviour must not depend on `VERIFIER_ENABLED`.
  - Runs stopped at round 1 by approval count the same in both figures.
  - Rejections that turned a correct round-1 diagnosis into a wrong final answer are counted
    separately (**harmful rejections**).
- **Limit:** this measures what the verifier changes in our pipeline. It cannot show what an
  agent that *knows* no one checks it would do differently.
- `VERIFIER_ENABLED` stays as a development switch (cheaper debugging), not as an evaluation arm.
  `VERIFIER_MODEL_ID` with a different model stays an optional arm, as in ADR-0008.

### 5. Graders

- **Code** grades everything that has a reference answer: category, component, secondaries,
  inconclusive / no-PR behaviour, the fix checks (`git apply --check`, `terraform validate`),
  and the process metrics.
- **Human (the user)** grades the 10 follow-ups (correct & supported / partial / incorrect) using
  a rubric precise enough that a second SRE would reach the same verdict. If an LLM grader is
  added later, it is calibrated against these human grades first and given an "unknown" option.
- **Transcript review** of every failed run (ADR-0009, `eval/error-analysis.md`), also to catch
  broken tasks: a task at 0 % over all trials is checked before it counts against the agent.
- Each task has a **reference solution**: the expected answer with the evidence that supports
  it, written and checked before the first run.

### 6. Regression suite (replaced by §11)

- 4 tasks (3 synthetic, one per main category, plus the alert-noise control), run with Sonnet
  on manual dispatch in GitHub Actions after changes to prompts, skills, schemas or tools. The
  cost cap applies.
- Tasks that reach pass^3 = 100 % in the pilots may graduate into it. CI with the mocked model is
  unchanged.

### 7. Cost

- Final evaluation: 30 tasks × 3 trials = 90 runs. At an estimated US$0.5–1 per run
  (Opus, both roles) that is about **US$45–90**, plus pilots and regression runs on Sonnet.
- This is an estimate, not a measurement. It is replaced by pilot figures in phase 2, and the
  RCAEval window trimming is sized so a case stays under the run cost cap.

### 8. When

- **Step 1.1:** the replay format leaves room for an external source (no AWS-specific fields
  required) and for `key_sources` and reference solutions.
- **Phase 2:**
  - 12 variants and 3 controls;
  - RCAEval converter, seeded selection and the external set;
  - round-1 grading;
  - Wilson intervals, pass^3 and process metrics in the report;
  - the regression workflow;
  - pilots and transcript review.
- **Phase 6:** the full set on AgentCore (replay mode), 3 trials each.

### 9. Model freeze and training-data contamination (added 2026-12-28)

- **Freeze.** The model id and effort of each role are fixed when the pilots end, because the cost
  threshold and the round limit are set from pilot figures. They stay fixed through the final
  evaluation. If a change is forced (e.g. a retirement), the pilots and every final run are
  repeated. Each run already records the exact model id and effort. The regression suite on Sonnet
  is outside the freeze and never enters the results.
- **RCAEval may be in the training data.** It has been public since December 2024 and Opus 5.6 was
  trained on data up to October 2026. We cannot check whether the model saw it. Removing case ids
  and the benchmark's name lowers the risk of recall, but the service names of Online Boutique and
  Train Ticket are still recognisable. The thesis states this limit next to the RCAEval accuracy,
  which could be too high because of it.
- **H1 does not have this problem.** The 20 synthetic tasks are written after that cutoff. This
  repository is public, so a model trained later could have seen the scenarios and their expected
  answers: one more reason for the freeze.

### 10. Development and held-out tasks (added 2026-12-28)

If we adjust prompts, skills or limits by looking at tasks that also count for H1, H1 measures how
well we tuned to them. The regression suite would make this worse, because it runs on every change.
So each task belongs to one split, a required field of the scenario format (`development` or
`held_out`):

| Split | Synthetic tasks | Used for |
|---|---|---|
| `development` (6) | 5 base scenarios, alert-noise control | building the agent, pilots, regression suite |
| `held_out` (14) | 12 variants, evidence-gap and traffic-surge controls | final evaluation only |

- The 10 RCAEval tasks are held out too. The check that a converted case stays under the cost cap
  (§1) uses a case outside the 10 selected ones.
- **The agent never runs on a held-out task before the final evaluation.** Until then only code
  checks them: the schema, the replay servers and the reference solution. The runner refuses
  held-out tasks unless it is started in final-evaluation mode.
- If a held-out task turns out to be broken in the final evaluation, it is fixed and its trials are
  repeated, and the report says so. Prompts, skills and limits do not change in response to held-out
  results. If they had to, every final run would be repeated and the results labelled as no longer
  held out.
- **H1 accuracy is met only if both figures reach 70 %:** the 20 synthetic tasks and the 14 held-out
  ones. Each is reported with its own interval (at 70 % observed: 48–85 % and 44–87 %). This is fixed
  now, before any result exists, and replaces the single figure in §3.
- **Limit:** the same people write the base scenarios, the variants and the prompts, and a variant
  shares its fault type with a base scenario. Held-out here means "never used for tuning", not
  "independent". RCAEval covers independence.

### 11. Automatic regression suite (added 2026-12-28, replaces §6)

Anthropic recommends automated evals in CI/CD, "running on each agent change and model upgrade". The
agent is evaluated before a change is merged, not after.

- **Every PR:** lint, unit tests and simulations with a mocked model, as today. No model cost.
- **PRs that change the agent's behaviour** (prompts, skills, schemas, tools, pipeline, regression
  scenarios): up to 4 development tasks × 3 trials on Sonnet 5.6: base scenarios with different
  main causes, plus the alert-noise control. If fewer than 4 are stable, the
  suite is smaller. Drafts and forks do not run it. A new push cancels the run in progress. Manual dispatch stays available.
- **Gate:** the check fails if any task fails 2 or more of its 3 trials.
  - It catches large breaks only. With 4 tasks that each pass 95 % of the time, it blocks a good PR
    about 3 % of the time; at 90 % it would be 11 %. A task that drops to 50 % is caught half of the
    time.
  - So a task enters the suite only after passing 9 of 9 trials on Sonnet, and leaves it if it
    proves unstable. 3 of 3 is not enough: a task that passes 80 % of the time gets 3 of 3 about half
    of the time, and 9 of 9 about 13 %. Smaller drops are read in the table, not enforced.
- **Report:** a PR comment compares the run with the baseline: accuracy, cost, time and tool calls
  per task.
- **Baseline:** `eval/regression/baseline.json`, committed. It holds the results per task, the commit
  and the model id. A PR that changes behaviour on purpose updates it, so the new level is reviewed
  like any other change and `main` needs no extra run.
- **Cost:** at most 12 runs, an estimated US$3–6 per execution at half of the Opus estimate in §7, replaced by
  measured figures in phase 2. A cap per workflow stops the suite, on top of the cap per run. A
  capped suite is reported as incomplete and does not pass.
- **Changing an evaluation model** (`AGENT_MODEL_ID`, `VERIFIER_MODEL_ID`) is not covered: a suite on
  Sonnet says nothing about Opus. That change repeats the pilots with the new model (§9).
- **Implementation notes for phase 2:**
  - The workflow has no `paths:` filter. A required check skipped by path filtering stays pending
    and blocks the merge, while a job skipped with `if` reports success. A first job detects the
    changed paths.
  - It authenticates to the Claude API with workload identity federation from GitHub Actions, so no
    API key is stored. The rule must match this repository's subject only, and the job needs
    its own federation rule and a workspace with a spend limit.
- **When the thesis can call the project "eval-driven":** the evals are written before the
  capability (scenario 1 before the agent), and a change is accepted or rejected by their
  result. Until this suite exists the accurate wording is "designed for".

## Consequences

- H1 rests on 20 tasks instead of 5 and is reported with an honest interval. The thesis can say
  how precise the result is, not just what it was.
- Controls measure overclaiming, the failure that costs an on-call team the most trust.
- An external benchmark checks our own scenarios. A large gap between synthetic and RCAEval
  accuracy is itself a finding: it would mean the scenarios are easier than real telemetry.
- The verifier's value is measured at no extra cost, though less cleanly than with a separate
  arm. The thesis states the limit in §4.
- More scenario-writing in phase 2. The variants reuse the base builders; the converter is
  one script.
- RCAEval adds a dependency on an external dataset revision. It is pinned and checksummed, and
  the licence travels with the data.

## Sources (consulted 2026-12-16)

Official / primary
- Anthropic, *Demystifying evals for AI agents* (2026-01-09): https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents
- RCAEval repository (README, dataset licence, agent export): https://github.com/phamquiluan/RCAEval
- RCAEval dataset on Hugging Face (licence MIT, `cases` index): https://huggingface.co/datasets/phamquiluan/RCAEval
- RCAEval on Zenodo: https://zenodo.org/records/14590730
- Hugging Face dataset viewer API (`cases` index) and Hub API (revision, per-case file lists), queried 2026-12-16: https://datasets-server.huggingface.co/rows?dataset=phamquiluan/RCAEval&config=cases&split=train, https://huggingface.co/api/datasets/phamquiluan/RCAEval
- OpenRCA repository: https://github.com/microsoft/OpenRCA
- E. B. Wilson, "Probable inference, the law of succession, and statistical inference", *Journal of the American Statistical Association* 22 (1927): https://doi.org/10.1080/01621459.1927.10502953

Academic, peer-reviewed
- Pham, Zhang, Ha, Salim & Zhang, *RCAEval: A Benchmark for Root Cause Analysis of Microservice Systems with Telemetry Data*, WWW '25 Companion: https://doi.org/10.1145/3701716.3715290 (arXiv 2412.17015)
- Xu et al., *OpenRCA: Can Large Language Models Locate the Root Cause of Software Failures?*, ICLR 2025: https://openreview.net/forum?id=M4qNIzQYpd
- Yao et al., *τ-bench* (origin of pass^k), arXiv 2406.12045: https://arxiv.org/abs/2406.12045
- Riddell et al., *Stalled, Biased, and Confused: Uncovering Reasoning Failures in LLMs for Cloud-Based Root Cause Analysis*, FORGE 2026, arXiv 2601.22208: https://arxiv.org/abs/2601.22208

Academic, preprints (2026; some read only in part)
- Wang et al., *Cloud-OpsBench: A Reproducible Benchmark for Agentic Root Cause Analysis in Cloud Systems*, arXiv 2603.00468: https://arxiv.org/abs/2603.00468
- Gong et al., *ORCA-bench: How Ready Are Language Model Agents for Oncall?*, arXiv 2607.28545: https://arxiv.org/abs/2607.28545
- Buljić, *Does Graph Structure Earn Its Place in Microservice Root-Cause Analysis? … What the Benchmark Was Really Measuring*, arXiv 2609.27069 (full text): https://arxiv.org/html/2609.27069v1
- Husom et al., *Harness Matters: Code Execution versus Analytical Tools for Agentic Root Cause Analysis*, arXiv 2612.24182 (abstract only): https://arxiv.org/abs/2612.24182

Added with the 2026-12-28 amendment
- Claude Opus 5.6 overview (training data cutoff, consulted 2026-12-28): https://platform.claude.com/docs/en/models/opus-5-6/overview
- Anthropic, *Demystifying evals for AI agents* (eval-driven development, regression evals, CI/CD; read again 2026-12-28): https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents
- GitHub Docs, troubleshooting required status checks (skipped workflows and jobs, consulted 2026-12-28): https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/collaborating-on-repositories-with-code-quality-features/troubleshooting-required-status-checks
- Claude API, workload identity federation and its GitHub Actions guide (consulted 2026-12-28): https://platform.claude.com/docs/en/manage-claude/workload-identity-federation, https://platform.claude.com/docs/en/manage-claude/wif-providers/github-actions
