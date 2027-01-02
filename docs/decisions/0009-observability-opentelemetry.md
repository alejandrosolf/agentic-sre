# ADR-0009: Observability with OpenTelemetry

- **Status:** accepted
- **Date:** 2026-12-16
- **Relates to:** [ADR-0003](0003-single-agent-plus-verifier.md) and
  [ADR-0008](0008-evidence-bound-judge.md) (what a run does),
  [ADR-0005](0005-walking-skeleton.md) (Runtime, cost hygiene),
  [ADR-0004](0004-replay-and-real-tool-modes.md) (tool modes, Policy)

> **Amended by [ADR-0010](0010-evaluation-strategy.md) (2026-12-16):** the evaluation report shows the
> verifier lift (round-1 vs final accuracy) instead of the with/without-verifier experiment.

> **Amended 2027-01-02:** layout of the operational dashboard (§5), two attributes it needs (§2) and
> local data kept for one year (§3, §7). Whether CloudWatch keeps more than 3 days is decided in phase 3.

## Context

A run makes several model calls (agent and verifier, up to 3 rounds), many tool calls across MCP
servers, and loads skills. It can fail in many places. Each run needs to show what happened, how
long each step took and what it cost. This serves three purposes:

1. **Debugging** during development and the pilots: which tool was queried, what it returned, why
   the verifier rejected the answer.
2. **AgentOps** once deployed: error rates, latency, spend, verdicts and blocked writes over time.
3. **Thesis evidence**: the build-vs-buy question asks whether an SRE team can run this
   itself, and operating it includes seeing inside it.

The per-run metrics record (CLAUDE.md §5) already holds the evaluation data. This ADR decides how
the *operational* view is produced, where it goes, and what may appear in it.

## Evidence (verified 2026-12-16)

1. **OpenTelemetry (OTel)** is the vendor-neutral CNCF standard for traces, metrics and logs:
   a specification, language SDKs, the OTLP wire protocol and the Collector. The GenAI semantic
   conventions (`gen_ai.*`) define names for model calls (`chat`), agents (`invoke_agent`) and
   tools (`execute_tool`). They moved to their own repository (`semantic-conventions-genai`) and
   are still marked *Development* (subject to change).
2. **Strands Agents emits OTel natively** (docs and the installed `strands-agents` 1.69 source):
   - Spans are agent → event-loop cycle → model invoke (`chat`) and tool (`execute_tool <tool>`).
     They carry `gen_ai.request.model`, `gen_ai.usage.input_tokens` / `output_tokens` /
     `cache_read.input_tokens` / `cache_creation.input_tokens`, `gen_ai.tool.name`,
     `gen_ai.tool.call.id` and `gen_ai.tool.status`.
   - Setup: `StrandsTelemetry().setup_otlp_exporter()` (extra `strands-agents[otel]`) uses the
     standard `OTEL_EXPORTER_OTLP_ENDPOINT` / `_HEADERS` and `OTEL_SERVICE_NAME` variables. If a
     global tracer provider already exists (for example from ADOT), Strands uses it.
     `StrandsTelemetry(tracer_provider=...)` adds exporters to an existing provider without
     replacing it. `setup_otlp_exporter(**kwargs)` passes its arguments to `OTLPSpanExporter`, so
     a second exporter can get its endpoint and headers explicitly.
   - Metrics (`setup_meter`): `strands.tool.call_count` / `success_count` / `error_count` /
     `duration`, `strands.event_loop.cycle_count` / `cycle_duration` / `latency`, token counters
     including cache read and write, and `strands.model.time_to_first_token`.
   - `OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental` switches to the latest `gen_ai`
     conventions. In that mode tool spans also record `gen_ai.tool.call.arguments` and
     `gen_ai.tool.call.result`. `gen_ai_usage_on_model_spans_only` puts token usage only on
     `chat` spans, so backends that add up every span do not count tokens twice.
   - **Content is captured by default.** Prompts, responses, system prompt and tool inputs and
     outputs are recorded unredacted, as span events or attributes. Adding the token
     `gen_ai_unredacted_attributes=` (empty list) to the same variable turns on redaction. Every
     sensitive attribute is then replaced with `[REDACTED]`: `gen_ai.input.messages`,
     `gen_ai.output.messages`, `gen_ai.system_instructions`, `gen_ai.tool.call.arguments` and
     `gen_ai.tool.call.result`. A list after the `=` keeps the named attributes unredacted.
   - Custom data: `Agent(trace_attributes={...})` stamps attributes on the agent's spans. Our
     own spans come from `opentelemetry.trace.get_tracer(...)`. Sampling uses the standard
     `OTEL_TRACES_SAMPLER` variables.
   - **Skills have no spans of their own.** A grep of `strands/vended_plugins/skills/` finds no
     tracer or span. Activating a skill is a call to the plugin's `skills` tool (argument
     `skill_name`), so it shows up as an `execute_tool skills` span. With redaction on, the skill
     name in the arguments is hidden.
3. **AgentCore Observability** (AWS docs):
   - Uses the AWS Distro for OpenTelemetry (ADOT, `aws-opentelemetry-distro`) in-process. Spans
     go to CloudWatch through X-Ray, metrics go to the `bedrock-agentcore` namespace, and the
     GenAI Observability page in CloudWatch shows sessions, traces and tool calls.
   - Needs a one-time, account-wide setup: CloudWatch Transaction Search. Its indexing
     percentage is set with `UpdateIndexingRule`.
   - New agents send spans to their own log group (`spans` stream in
     `/aws/bedrock-agentcore/runtimes/<agent_id>-<endpoint>`) instead of the shared `aws/spans`
     group. This needs ADOT ≥ 0.18.0 and `logs:PutResourcePolicy` on the execution role. Our
     3-day retention on that log group then covers spans too.
   - `DISABLE_ADOT_OBSERVABILITY=true` removes the Runtime's default ADOT settings, to export
     somewhere else instead. Since 2026-11-16, `OTEL_RESOURCE_ATTRIBUTES` / `OTEL_SERVICE_NAME`
     are merged with the Runtime's own attributes.
4. **Grafana**:
   - `grafana/otel-lgtm` is one Docker image with an OTel Collector, Grafana, Tempo (traces),
     Prometheus (metrics) and Loki (logs). It is for development and testing, not production.
     OTLP comes in on 4317 (gRPC) / 4318 (HTTP) and the UI is on 3000. Dashboards are provisioned
     by mounting JSON plus a provisioning YAML.
   - Grafana Cloud accepts OTLP directly. The endpoint ends in `/otlp` and uses basic auth: the
     instance id with an access-policy token that has `traces:write` and `metrics:write`. No
     Collector is needed. It has an AgentCore Runtime integration guide and lists Strands among
     its supported frameworks.
   - That guide sets `DISABLE_ADOT_OBSERVABILITY=true`, which drops the CloudWatch path. No
     documented recipe was found for exporting to CloudWatch and another OTLP backend at once
     from the Runtime. Grafana Cloud removes tool arguments and results from stored traces.
   - Free plan: 14-day retention for all signals. The sizes quoted on the pricing pages are
     10k active metric series, 50 GB logs and 50 GB traces per month. These sizes were not on the
     free-tier page itself, so they are to be re-checked when the account is created.
   - Terraform: the `grafana/grafana` provider's `grafana_dashboard` resource takes the JSON
     (`config_json = file(...)`). It authenticates with a stack service-account token.

## Decision

### 1. One telemetry source: Strands' OpenTelemetry

Strands' OTel telemetry is the only source of traces and operational metrics. We add no other
tracing library and no vendor SDK. The `gen_ai.*` conventions are followed where they exist
(`OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental,gen_ai_usage_on_model_spans_only`).
Our own names use the `agentic_sre.*` prefix. Because the GenAI conventions are still in
development, the Strands version is pinned and dashboards are re-checked when it is upgraded.

### 2. Custom `agentic_sre.*` attributes

The pipeline opens one root span per run, `agentic_sre.run`, and Strands' spans nest under it.
The metrics hooks that already build the run record set the attributes. Each value is set once,
in the place that owns it.

| Attribute | Where | Values |
|---|---|---|
| `agentic_sre.role` | agent spans (`trace_attributes`) | `agent` \| `verifier` |
| `agentic_sre.request_type` | run | `full_diagnosis` \| `point_question` \| `follow_up` \| `open_pr` |
| `agentic_sre.round` | agent and verifier spans | 1–3 |
| `agentic_sre.verifier.verdict`, `.reason` | verifier span | `approved` \| `rejected`, short reason |
| `agentic_sre.citation_check.failures` | run, per round | count |
| `agentic_sre.cost_usd` | run, each role span and each model call | estimated cost (price table) |
| `agentic_sre.stop_reason` | run | `approved` \| `early_stop` \| `max_rounds` \| `aborted_cost_cap` \| `error` |
| `agentic_sre.inconclusive` | run | `true` when the answer is an unconfirmed hypothesis |
| `agentic_sre.skill.name` | `execute_tool skills` span (tool hook) | skill loaded |
| `agentic_sre.tool.server` | tool spans | `logs_metrics` \| `changes` \| `tickets` \| `runbooks` \| `github` |
| `agentic_sre.tools_mode` | run | `replay` \| `real` |
| `agentic_sre.scenario` | run, evaluation only | scenario id |
| `agentic_sre.policy.denied` | tool span | `true` when the Gateway/Cedar denied the call |

- `agentic_sre.skill.name` is set by a hook on the `skills` tool call. This keeps it visible
  when content redaction hides the tool arguments.
- `agentic_sre.scenario` is set by the pipeline from configuration and is only exported. It is
  never put in a prompt or a tool argument (CLAUDE.md §5: no hints to the agent).
- `agentic_sre.policy.denied` is set when the Gateway rejects a call with a policy decision
  (phase 3 onwards). How a denial reaches the agent is verified in that phase.
- Two custom counters, `agentic_sre.runs` (by request type and stop reason) and
  `agentic_sre.cost_usd`, are emitted at the end of each run. Cumulative cost can then be read
  from metrics without scanning traces.

### 3. Local: `grafana/otel-lgtm` with docker compose

`infra/local/docker-compose.yml` runs `grafana/otel-lgtm` (image tag pinned) on ports 3000, 4317
and 4318. It mounts the dashboards from `infra/grafana/` and keeps its data in a volume for one
year (the image's retention settings are checked in step 1.3). The CLI turns on Strands' OTLP exporter
when `OTEL_EXPORTER_OTLP_ENDPOINT` is set (`http://localhost:4318`). When it is unset, the CLI
exports nothing and tests run without telemetry. The variables are documented in `.env.example`.
Cost: zero.

### 4. Cloud: AgentCore Observability → CloudWatch, plus the same dashboard in Grafana Cloud

- **Base:** ADOT on the Runtime → CloudWatch / GenAI Observability, with Transaction Search on
  and spans in the Runtime's own log group (3-day retention). This works without a third party
  and gives the AgentCore view of sessions and traces. The account-wide Transaction Search
  setting and the role permission are a phase-3 change; ask before applying.
- **Grafana Cloud (free plan)**, with the same dashboards as locally. The user creates the
  account and the access-policy token. The token is stored in SSM SecureString like every other
  secret and is never put in Terraform state or the repo.
- **Planned route (to be verified in phase 3):** keep ADOT, and add a second
  `BatchSpanProcessor` with an OTLP exporter to Grafana Cloud on ADOT's tracer provider
  (`StrandsTelemetry(tracer_provider=...).setup_otlp_exporter(endpoint=..., headers=...)`). The
  endpoint and auth header come from our own variables, not the `OTEL_EXPORTER_OTLP_*` ones ADOT
  owns. Metrics need the same treatment.
- **Fallbacks, in order:**
  1. Grafana Cloud reads CloudWatch through its CloudWatch / X-Ray data sources, so nothing is
     exported twice.
  2. Grafana Cloud's documented path (`DISABLE_ADOT_OBSERVABILITY=true`, export only to Grafana
     Cloud). This gives up the CloudWatch GenAI view and is recorded as a trade-off if chosen.

### 5. Dashboards as code in `infra/grafana/`

- Dashboards are JSON files in `infra/grafana/dashboards/`. They reference data sources by
  template variables, so the same file works in `otel-lgtm` and in Grafana Cloud.
- Locally they are loaded by file provisioning. In the cloud they are managed with Terraform: the
  `grafana/grafana` provider and `grafana_dashboard` with `config_json = file(...)`.
- The cloud dashboards live in their own Terraform stack, `infra/terraform/envs/grafana`, so the
  AWS stack never needs Grafana credentials and the CI apply of the AWS stack does not depend on
  Grafana. The token is passed as `TF_VAR_...` from the environment, never in `tfvars`.
- **Operational dashboard** (from traces and metrics):
  - runs by request type and status (ok / error / cost cap);
  - model calls by role;
  - calls by tool and MCP server, with errors;
  - skills loaded;
  - tokens and cost per run, per role and cumulative;
  - latency end to end, per step and per tool;
  - verifier verdicts and rounds;
  - citation-check failures;
  - writes blocked by Policy.
- **Its layout (2027-01-02)**, top to bottom:
  1. totals: cost, cost per answer, response time (median and p95), number of answers, %
     approved, % inconclusive, average rounds;
  2. list of answers; choosing one loads its detail;
  3. "One answer: what happened": its steps in order, with role, round, model call, tool, MCP
     server, duration, cost and verdict.

  The design is our own: no JSON or queries copied from third-party dashboards. Prompts, tool
  arguments and results stay hidden in the cloud (§7), so the detail shows steps, not content.
- **Evaluation dashboard: a report generated by the eval runner, not a Grafana panel.**
  - The runner reads the run records in `runs/` and writes `eval/results/<date>/report.md`, with
    tables and charts as PNG. It covers accuracy per scenario (H1), consistency, mean cost and
    time against the H1 targets, the with/without-verifier experiment, follow-ups and fix
    grading.
  - Reasons:
    - The thesis needs results that are reproducible, versioned with the commit that produced
      them, and quotable.
    - Traces expire (3 days in CloudWatch, 14 days on the Grafana Cloud free plan); the run
      records do not.
    - The grading logic already lives in Python. Rebuilding it in PromQL would duplicate it.
  - Grafana shows runs as they happen; the report holds the results.

### 6. Sampling: 100 %

Every run is traced (`OTEL_TRACES_SAMPLER=always_on`). The volume is a few dozen runs per phase,
and a sampled-out run would be a missing data point in the evaluation. In CloudWatch, the
Transaction Search indexing percentage is also set to 100 %. Its cost is checked before the
phase-3 apply.

### 7. Privacy and security

- **Secrets and tokens never go in spans or logs.**
  - The model key, the WIF token, the Slack tokens, the GitHub App key and the Grafana token are
    only ever held in variables, SSM or HTTP headers.
  - None of them is a prompt, a tool argument or a span attribute.
  - The OTLP auth header is read from the environment, never logged.
  - A unit test checks that no exported span attribute matches known secret patterns
    (`sk-ant-`, `xox`, `glc_`, `ghs_`, PEM headers).
- **Prompt and tool content capture: configurable, on locally, off in the cloud.**
  - Strands' own switch is used; there is no new flag.
  - Locally `.env.example` leaves redaction off, because full content is the fastest way to
    debug the pilots and the data are synthetic.
  - In the cloud the Runtime sets `gen_ai_unredacted_attributes=` (redact all), which removes
    messages, system prompt and tool arguments and results from spans. Spans keep names, timings,
    token counts, status and `agentic_sre.*` attributes.
  - Content still matters for the transcript review. It comes from the run records, which hold
    the full transcript and stay with the eval runner. It does not come from traces.
  - Real mode (phase 5) reads seeded but real-service data, so redaction stays on there too.
- **Retention:** CloudWatch 3 days (log groups and Runtime span log group); Grafana Cloud free
  plan 14 days (the plan's fixed value); locally one year, in a volume.
  - Open, for phase 3: keep the Runtime's spans in CloudWatch for 365 days and read them from
    Grafana Cloud. It depends on whether the detail of one answer works with that data source.

### 8. Cost

- Local: zero.
- Cloud: CloudWatch ingestion of a few MB of spans and logs per phase, with 3-day retention; the
  AWS Budget (US$5/month) still applies. Grafana Cloud stays inside the free plan.
- 100 % sampling of a few dozen runs is far below the free plan's sizes. This is checked against
  the plan's usage page after the first cloud runs.

### 9. When

- **Step 1.3 (vertical slice):**
  - `strands-agents[otel]`, the exporter switch in the CLI, the `agentic_sre.run` span, and the
    attributes that exist by then (request type, cost, stop reason, tool server, mode,
    scenario);
  - `infra/local/` with `otel-lgtm`;
  - a first operational dashboard (runs, model and tool calls, tokens, cost, latency).
  
  Debugging the first pilot runs is the earliest point where it pays off, and the hooks that
  build the run record are written in this step anyway.
- **Step 1.4 (full core):** verifier, round and citation-check attributes, skills, and the
  dashboard panels for them.
- **Phase 3 (cloud):**
  - ADOT on the Runtime, Transaction Search, the span log group, the redaction setting;
  - the Grafana Cloud export route of §4;
  - the `infra/terraform/envs/grafana` stack;
  - `agentic_sre.policy.denied` once the Gateway and Cedar exist.
- **Phase 6:** the report's numbers are the thesis results. Dashboard screenshots are used as
  illustrations.

## Consequences

- ADR-0004 still keeps Grafana out of scope as a *tool the agent queries* for incident data.
  Here Grafana only observes our own system; the agent never reads from it.
- One instrumentation works locally and in the cloud. Changing the backend means changing
  environment variables, not code. This is the portability argument the thesis makes for MCP
  tools (ADR-0004), applied to observability.
- The operational view and the evaluation results are kept apart on purpose. Traces are
  short-lived and partly redacted; run records are durable and complete.
- Dual export from the Runtime is not documented. If neither the planned route nor fallback 1
  works, phase 3 takes fallback 2 and records the loss of the CloudWatch GenAI view.
- The `gen_ai.*` conventions may still change. Dashboards depend on attribute names, so a
  Strands upgrade can break panels; the pinned version and the re-check on upgrade cover this.
- Small extra work in 1.3/1.4 (one span, a handful of attributes, a hook, a compose file, one
  dashboard JSON) and a separate small Terraform stack in phase 3. It is logged in
  `docs/hours.md` like any other step, and counts toward the build-vs-buy effort.

## Sources (consulted 2026-12-16)

Official / primary
- Strands Agents, *Traces* (observability and evaluation): https://strandsagents.com/docs/user-guide/sdk/observability-evaluation/traces/
- `strands-agents` 1.69.0 source, `strands/telemetry/config.py`, `tracer.py`, `metrics_constants.py` and `strands/vended_plugins/skills/agent_skills.py` (read from the installed package, 2026-12-16)
- OpenTelemetry, *SDK environment variables*: https://opentelemetry.io/docs/specs/otel/configuration/sdk-environment-variables/
- OpenTelemetry, GenAI semantic conventions, agent spans: https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-agent-spans.md
- AWS, *Add observability to your Amazon Bedrock AgentCore resources*: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/observability-configure.html
- AWS, *Get started with AgentCore Observability*: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/observability-get-started.html
- AWS, *Self-hosted compute* (AgentCore Observability, ADOT variables): https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/acv-self-hosted-compute.html
- AWS Machine Learning Blog, *Monitor on-premises and multi-cloud AI agents with AgentCore Observability* (2026): https://aws.amazon.com/blogs/machine-learning/monitor-on-premises-and-multi-cloud-ai-agents-with-agentcore-observability/
- Grafana, *Docker OpenTelemetry LGTM*: https://grafana.com/docs/opentelemetry/docker-lgtm/
- Grafana, *Monitor agents on Amazon Bedrock AgentCore*: https://grafana.com/docs/grafana-cloud/observe-and-act/agent-observability/integrations/monitor-agents-on-amazon-bedrock-agentcore/
- Grafana, *Agent observability with Grafana Cloud* (get started): https://grafana.com/docs/grafana-cloud/observe-and-act/agent-observability/get-started/grafana-cloud/
- Grafana Learning Hub, *Two instance IDs* and *Direct export or a collector*: https://grafana.com/docs/learning-hub/intro-to-agent-observability/07-add-traces-and-metrics/31-two-instance-ids/, https://grafana.com/docs/learning-hub/intro-to-agent-observability/07-add-traces-and-metrics/32-direct-export-or-a-collector/
- Grafana, *What's included in Grafana Cloud Free*: https://grafana.com/products/cloud/free-tier/
- Grafana, *Pricing*: https://grafana.com/pricing/
- Grafana, *Create and manage a Grafana Cloud stack using Terraform*: https://grafana.com/docs/grafana/next/as-code/infrastructure-as-code/terraform/terraform-cloud-stack/
- Grafana, *Manage a self-managed Grafana instance using Terraform*: https://grafana.com/docs/grafana/latest/as-code/terraform/terraform-self-managed/

Secondary (community)
- Dash0, *OpenTelemetry GenAI semantic conventions explained* (updated 2026-09-14): https://www.dash0.com/knowledge/opentelemetry-genai-semantic-conventions-explained
- Langfuse, *Amazon Bedrock AgentCore integration* (uses `DISABLE_ADOT_OBSERVABILITY`): https://langfuse.com/integrations/frameworks/amazon-agentcore
- Confident AI, *AgentCore integration* (warns the CloudWatch path is not kept by default): https://www.confident-ai.com/docs/integrations/cloud-runtimes/agentcore
- AWS Builder Center, *Sending AgentCore telemetry to Datadog* (CloudWatch-connector workaround): https://builder.aws.com/content/3LZ6BdgEmSHTY9A5GtbWDEV6E6c/sending-agentcore-telemetry-traces-metrics-logs-to-datadog
- Grafana Community, *How to create the OTLP auth header for Grafana Cloud*: https://community.grafana.com/t/how-to-create-otlp-auth-header-otel-exporter-otlp-headers-for-grafana-cloud/128160
