---
paths:
  - "src/agentic_sre/core/**"
  - "infra/local/**"
  - "infra/grafana/**"
  - "infra/terraform/**"
---

# Observability

- **Observability (ADR-0009): OpenTelemetry, emitted by Strands**, the only source of traces and
  operational metrics. Follows the `gen_ai.*` conventions where they exist, plus `agentic_sre.*`
  attributes from the metrics hooks: role, request type, round, verifier verdict + reason,
  citation-check failures, estimated cost (run, role, model call), inconclusive, stop
  reason (incl. `aborted_cost_cap`), skill loaded,
  MCP server, tools mode, scenario (evaluation only, never shown to the agent), writes blocked by
  Policy.
  - Local: `grafana/otel-lgtm` via docker compose (`infra/local/`), data kept one
    year in a volume. Export is on only when
    `OTEL_EXPORTER_OTLP_ENDPOINT` is set.
  - Cloud: ADOT → CloudWatch / AgentCore Observability as the base (Transaction Search, spans in
    the Runtime log group), plus the same dashboards in Grafana Cloud (free plan; account created
    by the user, token in SSM). The dual-export route is verified in phase 3; fallbacks are in
    the ADR.
  - Dashboards are versioned JSON in `infra/grafana/`: file provisioning locally, Terraform
    (`grafana_dashboard`, own stack `envs/grafana`) in the cloud.
  - Operational dashboard, top to bottom: totals, list of answers, "One answer: what happened"
    (ADR-0009 §5). Own design; nothing copied from third-party dashboards.
  - Sampling 100 %.
  - Never put secrets or tokens in spans or logs. Prompt and tool content is captured locally;
    in the cloud it is redacted (Strands `gen_ai_unredacted_attributes=`).
  - The evaluation results come from the run records (runner report), not from traces.
