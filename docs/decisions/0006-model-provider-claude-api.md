# ADR-0006: Model provider — Claude API while Bedrock access to frontier models is gated

- **Status:** accepted
- **Date:** 2026-12-13
- **Amends:** ADR-0005 (model setting and cost control). ADR-0003's design is unchanged: the model
  stays behind the Model port and is chosen per role by environment variables.

> **Amended 2026-12-28:** both roles move from Claude Opus 5.5 to **Claude Opus 5.6**
> (`claude-opus-5-6`), still through the Claude API. See
> [Amendment: Claude Opus 5.6](#amendment-2026-12-28-claude-opus-56). The text below is kept as it was decided.
>
> **Note (ADR-0010):** "all data is synthetic" below is outdated: the evaluation also uses public
> benchmark data (RCAEval). The trade-off does not change, because that data is already public.

## Context

The design assumed Claude Opus 5.5 on Amazon Bedrock for both roles (ADR-0003, ADR-0005). While
setting up the walking skeleton (step 1.0b), the project's AWS account (standalone, created
2026-02, low spend history) could not use it. All tests ran in `us-east-1` with the AWS CLI and the
Bedrock console between 2026-12-12 and 2026-12-13.

| Attempt | Result |
|---|---|
| `GetFoundationModelAvailability`, Claude models from Haiku 4.5 to Opus 5.5 | `authorizationStatus: AUTHORIZED`, `entitlementAvailability: AVAILABLE`, `regionAvailability: AVAILABLE` for all; `agreementAvailability: NOT_AVAILABLE` |
| `Converse` with Haiku 4.5, Sonnet 4.6 and Opus 4.6 (`us.` profiles) | Answered |
| `Converse` with Opus 4.7, Opus 4.8, Sonnet 5, Sonnet 5.5, Opus 5.5 (`us.` and `global.` profiles) | `AccessDeniedException`: "*\<model\> is not available for this account … contact AWS Sales*" |
| Bedrock console workbench, Opus 4.6 | 404: "*Model use case details have not been submitted for this account*" |
| Anthropic first-time-use form submitted with `PutUseCaseForModelAccess` | Accepted. Opus 4.6 works in the console after ~15 minutes, and AWS Marketplace created the Opus 4.6 (Bedrock Edition) agreement. **Opus 5.5 is still denied.** |
| Claude Platform on AWS (Anthropic-operated Claude API, billed through AWS Marketplace) | Sign-up fails: "*AWS account registration is incomplete or revoked*". Outbound web identity federation was already enabled. |
| Claude API (first party), API key, `claude-opus-5-5` | Answered |

What the evidence says:

- **Newer Claude models on Bedrock are gated per account.** Community reports describe the same
  403 on several frontier models while older ones work, even on long-lived accounts. AWS Support
  and Sales replies quoted in those reports say access depends on "eligibility factors" such as
  account usage history and spend, and that Claude 5 models are "being slowly rolled out to
  customers based on account history and spend". Replies took 26–32 days, and in the reported
  cases access was not granted. These are secondary sources; AWS publishes no criteria.
- **The Anthropic use-case form is a separate, earlier gate.** It was missing and is required even
  for Opus 4.6. It did not unlock Opus 5.5.
- **Marketplace itself works for this account:** the Opus 4.6 agreement was created. So the Claude
  Platform on AWS rejection is a separate eligibility check, not a general Marketplace block.
- The best model Bedrock allows here, Opus 4.6, is four generations behind (4.7, 4.8, 5, 5.5) and
  costs more per token: $5 / $25 per MTok versus $4 / $20 for Opus 5.5 on the Claude API.

Why the model matters for the thesis: H1 measures whether an in-house build reaches acceptable
accuracy, cost and time. Commercial products compete with frontier models. Evaluating with a
model four generations old would likely underestimate what an in-house team can build today and
bias the build-vs-buy conclusion against building.

## Decision

**Both roles use Claude Opus 5.5 through the Claude API (first party).** The model stays behind the
Model port, so only the adapter and environment variables change:

| Where | Adapter | Authentication |
|---|---|---|
| Local CLI (development, pilots) | Claude API | API key in `.env` (gitignored), from a Claude Console workspace with a low monthly spend limit |
| AgentCore Runtime | Claude API | **Workload identity federation (WIF), no stored key.** The Runtime role calls STS `GetWebIdentityToken` (audience `https://api.anthropic.com`), and the Anthropic SDK exchanges the AWS-signed token for a short-lived access token (`WorkloadIdentityCredentials`). The federation rule matches the Runtime role ARN exactly. |
| Fallback | Bedrock | IAM; Opus 4.6 is the best model available on this account |

- `MODEL_PROVIDER=anthropic|bedrock` selects the adapter. `AGENT_MODEL_ID` and `VERIFIER_MODEL_ID`
  take Claude API ids (`claude-opus-5-5`) or Bedrock ids, depending on the provider.
- The Bedrock adapter is kept for the fallback and for the revisit criterion below. A Bedrock run
  is never mixed into the evaluation results without being labeled as such.
- WIF configuration ids (organization, service account, federation rule, workspace) are not
  secrets. Terraform passes them to the Runtime as environment variables.
- The Claude Console only accepts IAM **role** ARNs in a federation rule: an IAM user ARN was
  rejected (verified 2026-12-13). This is why local development uses an API key. The STS token for
  an IAM user does carry `sub = arn:aws:iam::<account>:user/<name>`, so a local dev role assumed by
  the user would also work if the key ever needs to go.

### Consequences

- **API surface:** the Claude Messages API instead of Bedrock Converse. Features reach this API
  first. The Converse-only limitation on Anthropic Tool Search (ADR-0003) no longer applies.
- **Data path:** model inference runs on Anthropic's platform, not AWS. Prompts and tool output
  leave AWS. This is acceptable because all data is synthetic. A real adopter has to weigh it
  (data processing terms, residency through `inference_geo`), and the thesis reports it as a
  trade-off.
- **Billing and cost control:**
  - Model spend is billed by Anthropic (prepaid credits), not on the AWS bill, so the AWS Budget
    cannot see it.
  - Controls: prepaid credits (spending stops when they run out), a monthly spend limit on the
    Claude Console workspace, and the per-run cap (`RUN_COST_CAP_USD`).
  - The AWS Budget (US$5) stays for AWS-side costs. Its 100 % action now denies
    `sts:GetWebIdentityToken` (and Bedrock invocation, for the fallback) to the Runtime role.
  - The Runtime answers "Monthly budget limit reached." when the model call is refused for spend
    or credit limits, or when access is denied.
- **Network:** the Runtime needs outbound HTTPS to `api.anthropic.com`. Public network mode
  provides it, with no NAT.
- **To verify at implementation (step 1.0b):**
  - whether Strands' `AnthropicModel` (extra `strands-agents[anthropic]`) accepts the SDK's
    `credentials=` through `client_args`; otherwise a small Model adapter builds the client;
  - the exact error types for spend limits and empty credit;
  - the per-token prices to put in the price table.
- **Verified 2026-12-14 (anthropic 2.20.0, strands-agents 1.69.0):** `AnthropicModel` passes
  `client_args` to `anthropic.AsyncAnthropic(**client_args)`, which accepts
  `credentials=WorkloadIdentityCredentials(...)`, so no custom adapter is needed. Effort goes in
  `params={"output_config": {"effort": ...}}`. A live call to `claude-opus-5-5` through
  `AnthropicModel` with an API key succeeded. Spend and credit errors are not documented as one
  type. The Runtime treats 402, a 400 that mentions credit or spend limits, and an `AccessDenied`
  from STS as a budget denial. A 403 is not, because a misconfigured federation rule returns it too. Confirm this when a limit is actually hit.
- **For the thesis (build vs buy):**
  - Model access on a cloud provider depends on the account's history and spend, not only on the
    architecture. A new team or account can be locked out of frontier models for weeks.
  - Ports and adapters made the switch cheap: an adapter and environment variables, no change to
    the core.
  - The cost of finding and working around the gate is logged in `docs/hours.md`.

## Revisit criterion

If AWS grants Opus 5.5 on Bedrock, or the Claude Platform on AWS sign-up succeeds, write a new ADR
deciding whether to move back. Both keep inference and billing inside AWS. The user asks AWS
Support (Account and billing) to review the account's Bedrock model eligibility and Marketplace
registration, and the outcome is recorded here.

## Amendment (2026-12-28): Claude Opus 5.6

Anthropic released Claude Opus 5.6 on 2026-12-21. Both roles use it from now on (`claude-opus-5-6`),
and Claude Sonnet 5.6 (`claude-sonnet-5-6`) replaces Sonnet 5.5 for development and the regression
suite. Moving now, before any scenario or pilot exists, costs one configuration change; moving
later would mean repeating runs.

**What stays the same:** the provider, WIF, the prices ($4 / $20 per MTok, cache read $0.20), the
effort levels, and the rejection of sampling parameters and forced `tool_choice`. Opus 5.6 retires
no earlier than 2027-12-21 (Opus 5.5: 2027-09-22), after the thesis defense.

**Effort:** `high` stays explicit for both roles (ADR-0008). Anthropic recommends starting at
`medium` and testing, so the pilots compare the two levels before the freeze (ADR-0010).

**Data retention:** Opus 5.6 requires 30-day retention of prompts and outputs. An organization with
standard retention already meets it. A real adopter under zero data retention cannot use this model
without Anthropic's authorization, which adds to the data-path trade-off above.

**Checked with live calls (anthropic 2.20.0, strands-agents 1.69.0, effort `high`):**

| Check | Result |
|---|---|
| `claude-opus-5-6` with the local API key, whose workspace is the Runtime's | Answers, so the retention requirement is met |
| Two user turns with tool use | Works; thinking blocks are replayed unchanged |
| Forced structured output | Strands does not know the id (nor does 1.70.0): a 400, then a retry with native structured output succeeds. A `model_info` override avoids the 400 |
| Structured output requested only in the last turn | Strands adds a tool, which edits the history: a 400, then a retry **without the earlier thinking** |
| Structured output model set on the agent from the first call | No 400; the thinking is kept |
| `claude-sonnet-5-6`: two turns with tool use, then structured output | Works, with the same history-edit retry |

`claude-opus-5-6` through WIF was checked after the deploy (2026-12-28): an @mention was answered
from the Runtime (`end_turn`, 74 / 374 tokens, 4.8 s).

**Rules that follow:**

- **Append-only history.** System prompt, tool list and past messages never change within a
  session. The structured output model is set on the agent from the start. Strands' default
  sliding window (40 messages) is replaced by `NullConversationManager`: a three-round
  investigation could pass 40 messages, and trimming would drop evidence and reasoning. Context
  size is not the limit (1M tokens); the per-run cost cap is.
- **Only a finished answer is shown.** A `refusal` is an HTTP 200 that can carry partial text, and
  Strands reports it only as a stop reason (it drops the refusal category). The Runtime now posts a
  fixed message for any stop reason other than `end_turn`, and logs the reason.
- **No automatic fallback model.** Anthropic offers a server-side fallback to an older model after
  a refusal. It is not enabled, because a run would then mix models. A refusal is recorded as the
  run's stop reason and counts as a failed run.
- **`schema_enforcement_failed`** (HTTP 200, output does not match the schema) is handled in step
  1.3, when structured output exists: discard the output and retry a limited number of times.

## Sources (consulted 2026-12-12 to 2026-12-13)

Anthropic
- Models overview (ids per platform, prices, effort defaults, Opus 4.x vs 5.5): https://platform.claude.com/docs/en/about-claude/models/overview
- Rate limits, usage tiers and spend limits: https://platform.claude.com/docs/en/api/rate-limits
- Workload identity federation with AWS: https://platform.claude.com/docs/en/manage-claude/wif-providers/aws
- Workload identity federation, changelog (general availability): https://claude.com/changelog/workload-identity-federation
- Secure access to the Claude Platform with Workload Identity Federation (blog): https://claude.com/blog/workload-identity-federation
- Claude Platform on AWS: https://platform.claude.com/docs/en/build-with-claude/claude-platform-on-aws
- Claude on Amazon Bedrock: https://docs.anthropic.com/en/api/claude-on-amazon-bedrock

AWS
- Simplified model access in Amazon Bedrock (Anthropic first-time-use form): https://aws.amazon.com/blogs/security/simplified-amazon-bedrock-model-access/
- Request access to models (`PutUseCaseForModelAccess` form fields): https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html
- `PutUseCaseForModelAccess` API reference: https://docs.aws.amazon.com/bedrock/latest/APIReference/API_PutUseCaseForModelAccess.html
- Resolve "Access denied" when invoking Bedrock serverless models (Knowledge Center): https://repost.aws/knowledge-center/bedrock-serverless-models-access-denied
- Troubleshoot Claude Managed Agents on Bedrock (403 "not available for this account" is not a permissions problem): https://docs.aws.amazon.com/bedrock/latest/userguide/claude-managed-agents-bedrock-troubleshooting.html
- What is Claude Platform on AWS?: https://docs.aws.amazon.com/claude-platform/latest/userguide/welcome.html
- Claude Platform on AWS, billing: https://docs.aws.amazon.com/claude-platform/latest/userguide/billing.html
- Introducing Claude Platform on AWS (AWS ML Blog): https://aws.amazon.com/blogs/machine-learning/introducing-claude-platform-on-aws-anthropics-native-platform-through-your-aws-account/
- Getting started with outbound identity federation (STS `GetWebIdentityToken`): https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_providers_outbound_getting_started.html

Strands Agents
- Anthropic model provider (`AnthropicModel`, `client_args`): https://strandsagents.com/latest/documentation/docs/user-guide/concepts/model-providers/anthropic/

Secondary sources (community reports; evidence of the gate, not authority)
- "AWS Might Not Let You Use Claude 5 Models" (blog, AWS Support reply quoted): https://blog.jwr.io/post/2026-07-31-aws-might-not-let-you-use-claude-5-models/
- "Claude 5 on Amazon Bedrock — every entitlement says yes, the runtime says no" (GitHub issue, AWS Sales reply quoted): https://github.com/systemaccounting/gradienterp/issues/14
- AWS re:Post, access denied for the latest Claude models while older ones work: https://repost.aws/questions/QUTDqHdeqwS8e1KWKOMMICAw/bedrock-access-denied-for-latest-claude-models-like-sonnet-5-and-opus-4-8-while-older-ones-works
- AWS re:Post, HTTP 403 "model is not available for this account": https://repost.aws/questions/QU_-WCZSBLQyyYo2VBbkwrqA/amazon-bedrock-http-403-model-is-not-available-for-this-account-when-invoking-claude-fable-5-claude-sonnet-5-claude-opus-4-7-and-claude-opus-4-8
- AWS re:Post, Anthropic models stay "not available" although the use case is stored: https://repost.aws/questions/QUnPrQ8R5KSWqkgYg0guyhHw/anthropic-models-stay-not-available-for-this-account-although-the-use-case-declaration-is-stored
- AWS re:Post, Claude Platform subscription "incomplete or revoked": https://repost.aws/questions/QUeNX28VDLQgK8yXl1Oe_PcQ/claude-platform-suddenly-revoked-on-22-jul-no-help-from-support

### Sources for the 2026-12-28 amendment (consulted 2026-12-22 to 2026-12-28)

- Claude Opus 5.6 overview (id, prices, release and retirement dates): https://platform.claude.com/docs/en/models/opus-5-6/overview
- Claude Opus 5.6 migration guide: https://platform.claude.com/docs/en/models/opus-5-6/migration-guide
- What's new in Claude Opus 5.6: https://platform.claude.com/docs/en/models/opus-5-6/whats-new-opus-5-6
- Prompting Claude Opus 5.6: https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-6
- API and data retention: https://platform.claude.com/docs/en/manage-claude/api-and-data-retention
- Model deprecations: https://platform.claude.com/docs/en/about-claude/model-deprecations
- Source code of strands-agents 1.69.0 (installed) and 1.70.0 (wheel): https://pypi.org/project/strands-agents/
