# ADR-0005: Walking skeleton (Slack → Lambda → AgentCore Runtime → Opus 5.5)

- **Status:** accepted and implemented (2026-12-14); model provider and model cost control amended by ADR-0006
- **Date:** 2026-12-12

> **Amended 2026-12-13 (ADR-0006):** Opus 5.5 is not available on Bedrock for this account. The
> Runtime calls Opus 5.5 through the Claude API, authenticated with workload identity federation;
> Bedrock is the fallback adapter. The rows and bullets below marked *(see ADR-0006)* are superseded.

## Context

Everything so far is documentation and local tests. The riskiest unknowns are in the platform, not
in the agent logic: Claude Opus 5.5 access on Bedrock, Python 3.14 on AgentCore Runtime, the Runtime
reading secrets and reaching Slack, and the Slack bridge. A thin end-to-end slice validates them
before the replay data and the agent core are built (step 1.0b, before 1.1).

## Decision

### Flow

```
@agent mention in Slack
  → Lambda bridge (Function URL): verify Slack signature, drop retries, ack in < 3 s
  → same Lambda, invoked asynchronously → InvokeAgentRuntime (IAM), session id derived from thread
  → AgentCore Runtime: Strands agent, Claude Opus 5.5 (Claude API, ADR-0006), no tools
  → Runtime posts the answer in the Slack thread
```

- **The Runtime posts the answer, not the Lambda.** This matches the final design (the core
  publishes through its Slack adapter) and validates what matters: the Runtime reading the Slack token
  from SSM with its own role, and reaching `slack.com` from its network. It also keeps the Lambda
  from waiting (and being billed) for the whole agent run. The Runtime's way of acknowledging an
  invocation and continuing in the background is verified at implementation. Streaming with plan and
  task cards comes in phase 4 without changing this shape.
- **No API Gateway.** A Lambda Function URL is a free HTTPS endpoint, which is all the Slack Events
  API needs. API Gateway adds features we do not need now (custom domain, per-client throttling, WAF,
  JWT/IAM authorizers that Slack cannot use, multiple routes). It can be put in front of the same
  Lambda later without code changes.
- **Slack cannot invoke the Runtime directly:** `InvokeAgentRuntime` requires SigV4 (IAM) or a
  JWT/OAuth bearer token, while Slack signs events with its own HMAC (`X-Slack-Signature`); Slack also
  requires a 200 within 3 s, retries otherwise, sends a `url_verification` challenge, and its thread
  id does not meet the Runtime's minimum session id length (`runtimeSessionId`: 33–256 characters). The bridge translates all of that and
  keeps Slack's format out of the core.

### Settings

| Topic | Decision |
|---|---|
| AWS account / region | Existing paid account (no other resources in it), `us-east-1` |
| Secrets | SSM Parameter Store, SecureString, standard tier (no fixed cost). Terraform creates the parameters with a placeholder and ignores value changes; real values are set with the AWS CLI, so they are never in the repo or the Terraform state |
| Model | Claude Opus 5.5, `effort=high` *(see ADR-0006: Claude API with workload identity federation; Bedrock is the fallback)* |
| Runtime | Direct code deploy (zip in S3, no ECR), `PYTHON_3_14`, short idle timeout |
| Lambda | Python 3.14, arm64. No reserved concurrency: the account quota is 10 and Lambda keeps 10 unreserved, so the reservation of 5 was rejected at apply (2026-12-14); the quota caps it instead |
| Function URL | Auth type NONE (Slack cannot sign SigV4); protection is the Slack signature, verified in code with a 5-minute timestamp tolerance |
| Slack app | Free workspace, app created from a manifest in the repo; bot scopes `app_mentions:read`, `chat:write`; event `app_mention`. Channel alerts come in phase 4 |
| Observability | AgentCore Observability off (billed); CloudWatch log retention 3 days |
| Tags | `project=agentic-sre` on every resource via the provider's `default_tags`, bootstrap included |
| Terraform state | S3 backend with native S3 locking; the state bucket comes from a small bootstrap stack |
| Who runs Terraform | The user, from the CLI, until the CI step below exists |

### Cost control

- Expected cost of the skeleton: well under US$1 per month of test use. Model tokens are almost
  all of it (~$0.01–0.05 per short answer); Lambda, SSM and the Runtime at test volume cost cents.
- **AWS Budget of US$5/month for the account** (the account has no other resources): alert at 80 %,
  and a **budget action at 100 %** (`APPLY_IAM_POLICY`) that attaches a policy denying Bedrock
  invocation to the Runtime role. A budget alone only notifies; the action stops spending.
  *(See ADR-0006: model spend is billed by Anthropic and invisible to AWS Budgets; it is capped by
  prepaid credits and a Claude Console workspace spend limit. The action also denies
  `sts:GetWebIdentityToken`.)*
- Not used: the native "AI budget" Bedrock block (verified 2026-12-12). It requires the management
  account of an AWS Organization with SCPs enabled and does not work in a standalone account; it also
  never blocks the management account itself.
- When model access is denied (or a spend limit is hit, ADR-0006), the Runtime answers in the thread "Monthly budget limit reached."
  instead of failing silently.
- How the IAM-policy action is reversed when the next budget period starts (automatically or by
  hand) is verified at implementation and documented in the setup guide. Billing data lags by
  hours, so the action is not instantaneous. Action-enabled budgets follow standard AWS Budgets
  pricing (verify the free allowance at implementation).
- Later, the per-run cap (`RUN_COST_CAP_USD`) stops a single expensive diagnosis.
- The skeleton stays deployed while it stays under the budget.

### Out of scope for the skeleton

Tools and MCP servers, Gateway, Memory, Policy, streaming / plan / task cards, the channel alert
trigger, the verifier.

### Verified at implementation (2026-12-14)

- **Acknowledge and continue:** the entrypoint starts the work as an `asyncio` task wrapped in
  `@app.async_task` (bedrock-agentcore 1.30.0) and returns `{"status": "accepted"}` at once. While
  the task runs, `/ping` reports `HealthyBusy`, so the session is not reclaimed as idle. Tested
  locally: ack in about 25 ms, `HealthyBusy` during the answer, `Healthy` after it.
- **Direct code deploy package:** Linux arm64 wheels (`uv pip install --python-platform
  aarch64-manylinux2014 --python-version 3.14 --only-binary=:all:`) and the `agentic_sre` package
  at the zip root, files 644 and folders 755, no `__pycache__`. The entry point is
  `agentic_sre/entrypoints/agentcore_app.py`. The Runtime zip is about 34 MB; the limit is 250 MB.
- **Runtime log group:** AgentCore creates `/aws/bedrock-agentcore/runtimes/<id>-DEFAULT` while it
  creates the Runtime (about 4 minutes), so Terraform imports it once to set the 3-day retention.
- **Function URL permissions:** creating a URL with auth `NONE` through the API added the two
  public statements itself (`lambda:InvokeFunctionUrl`, and `lambda:InvokeFunction` only via the
  URL), although the Lambda docs say only the console and SAM do. Terraform declares no
  `aws_lambda_permission`; declaring them collided with the automatic ones.
- **Budget action reversal:** the IAM policy is detached at the start of the next budget period,
  or by hand with `execute-budget-action --execution-type REVERSE_BUDGET_ACTION`. See
  [the setup guide](../setup-walking-skeleton.md).

### End-to-end results (2026-12-14)

Deployed with Terraform (22 resources; AWS provider 6.75.0). A mention in a Slack channel was
answered in the thread by Opus 5.5 (`effort=high`) through the Claude API with workload identity
federation, with no API key in AWS. Timings come from CloudWatch logs (Lambda `REPORT` lines and
Runtime logs). Cost is estimated at $4 / $20 per MTok.

| Run | Lambda ack to Slack | Runtime ack | Mention → "Thinking…" | Model | Tokens in / out | Est. cost |
|---|---|---|---|---|---|---|
| 1, no "Thinking…" message | 0.41 s (warm; cold init 0.41 s) | 3.54 s | n/a | 12.8 s (whole task) | 73 / 478 | ≈ US$0.010 |
| 2, with "Thinking…" message | 1.08 s (cold; init 0.22 s) | 0.007 s | ≈ 2–3 s | 9.7 s | 93 / 903 | ≈ US$0.019 |

- **Run 1 → run 2:** the Runtime's acknowledgement took 3.5 s because the background task did
  blocking work (SSM, building the agent) before its first `await`. Moving it to threads brought
  it to 7 ms, and cut the async Lambda from 5.6 s to 1.8 s billed.
- **"Thinking…" message:** the Runtime first posts "Thinking…" in the thread, then replaces it
  with the answer (`chat.update`, covered by `chat:write`). The 2–3 s before it appears are the
  Slack → Lambda delivery, the Lambda (SSM read, async self-invoke), the Runtime session start
  (cold: a new session per thread after 5 idle minutes) and the Runtime's SSM read and
  `chat.postMessage`. The Lambda could post it sooner, but only by giving it the bot token, which
  this ADR keeps out of the Lambda. Kept as is.
- **Formatting:** the model answers in Markdown, and Slack's `text` field shows `**bold**`
  literally. The Slack publisher handles formatting in phase 4.
- **Answer as a second reply (2026-12-20, replaces the `chat.update` above):** an edited message
  sends no notification, so the user could not tell when the answer was ready. The answer is now a
  new thread reply: a `markdown` block (standard Markdown, so `**bold**` renders; 12,000 characters
  per message) and a `context` footer with model, effort, tokens in / out and time
  (e.g. `claude-opus-5-5 (high) · 1234/569 tokens · 7.2 s`). The "Thinking…" message
  becomes "No tools used.", the place where tool calls will be listed. Cost joins the footer with
  the price table (step 1.3) and the verifier verdict with the verifier (step 1.4). CLAUDE.md §3
  follows the same split for the streamed steps.
  Verified 2026-12-20 with a test post: Slack accepts the `markdown` block from this bot without
  the Agents feature's `assistant:write` scope installed. If Slack ever rejects the blocks
  (`ok=false`), the answer is posted again as plain text.
- **Deploy findings** (fixed in Terraform):
  - Lambda reserved concurrency is rejected on this account (quota 10).
  - A 34 MB zip uploads as multipart, so its S3 ETag is not its MD5 and would redeploy the Runtime
    on every apply. The object is tracked with `source_hash`.
  - AgentCore creates the Runtime log group itself, so it is imported once.
  - A Function URL with auth `NONE` gets its public permissions automatically.
  - Creating or updating the Runtime takes about 4 minutes.

## Follow-up step: `ci/tf-plan-apply` (right after 1.0b)

- **GitHub OIDC to AWS**, no stored keys. The OIDC provider and roles are created once from the CLI
  in the bootstrap stack (CI cannot create the identity it uses to log in).
- **Roles:** `plan` (read-only plus state read), assumable by pull requests; `apply`, assumable only
  by `main` and by the protected destroy environment.
- **Workflows:**
  - PRs touching `infra/**`: `terraform fmt -check`, `validate`, `plan`, plan posted as a PR comment.
  - Merge to `main`: `apply`.
  - Manual `tf-destroy` (`workflow_dispatch`): requires typing the environment name and runs in a
    protected GitHub environment that needs the user's approval; destroys the main stack only.
- From then on CI applies; the CLI is kept for the bootstrap stack and emergencies. The bootstrap
  stack (state bucket, OIDC roles) is only ever destroyed from the CLI.

### Implemented and verified (2026-12-20)

- **OIDC subjects** (GitHub OIDC reference): pull requests `<prefix>:pull_request`, branch
  pushes `<prefix>:ref:refs/heads/main`, jobs in an environment `<prefix>:environment:<name>`.
  This repo was created after GitHub's mid-2026 switch to **immutable subjects**, so the prefix
  carries the owner and repo ids: `repo:alejandrosolf@133622595/agentic-sre@1485278735`, not
  `repo:alejandrosolf/agentic-sre`. The first PR run failed on the name-only form; the prefix is
  read from `gh api repos/<owner>/<repo>/actions/oidc/customization/sub`. Each role
  trusts an exact list (`StringEquals`) plus `aud = sts.amazonaws.com`. Fork PRs get no OIDC token,
  so the plan job is skipped for them.
- **Roles** (bootstrap):
  - `agentic-sre-ci-plan`: `ReadOnlyAccess`, which covers the state bucket and every resource the
    dev stack reads (checked against the policy's current version, including
    `bedrock-agentcore:Get*`). PR plans run with `-lock=false`, so the role writes nothing.
  - `agentic-sre-ci-apply`: `PowerUserAccess` plus `iam:*` on `role/agentic-sre-*` and
    `policy/agentic-sre-*`. Explicit denies stop it from touching its own CI roles and from
    deleting or reconfiguring the state bucket.
    It can only attach the project's own managed policies (`iam:PolicyARN` condition).
  - **Residual risk, accepted:** `ci-apply` can still write an inline policy on a project role and
    pass that role to a Lambda it creates. Whoever gets a commit onto `main` can therefore reach
    broad permissions. That was already close to true with `PowerUserAccess`. The control is
    `main` itself: PR required, CI green, only the user merges, and the role is assumable from
    `main` and `dev-destroy` only. Closing it fully needs a permissions boundary on every project
    role, which is left for when there is more than one maintainer.
- **`dev-destroy` environment:** required reviewer (the user), deployments from protected branches
  only. The repository is public, so environment reviewers are available on the free plan.
- **Slack secrets were in the state.** `ignore_changes = [value]` only stops Terraform writing the
  value. Refresh still reads the parameter decrypted and stores it, so both real values were in the
  state and in its 27 S3 versions (bucket private to the account). Fix:
  - the parameters leave Terraform through `removed { lifecycle { destroy = false } }`;
  - they are created and set only with the CLI, and Terraform builds their ARNs from the names;
  - a lifecycle rule expires old state versions (30 days, newest 10 kept);
  - the Signing Secret is rotated after the change. Rotating the bot token (revoke tokens and
    reinstall the app) was left to the user, given that the exposure was limited to the account.

  `value_wo` (write-only) was rejected: migrating to it sends the new placeholder and would
  overwrite the real values.
- **Reproducible zips.** `package.sh` sets every file time to 1980-01-01 UTC, sorts entries and
  drops extra attributes (`zip -X`). Two builds give the same MD5, so CI rebuilding the zips only
  redeploys on a real change.
- **Artifact lifecycle:** old runtime zip versions expire after 30 days, the newest 3 are kept.
- **Pinned actions** (by SHA, 2026-12-20): `actions/checkout` v7.0.1, `astral-sh/setup-uv`
  v10.4.2, `hashicorp/setup-terraform` v4.0.1 (Terraform 1.17.3, wrapper off),
  `aws-actions/configure-aws-credentials` v6.3.3.
- `budget_email` is `sensitive`, because plan comments are public.

## Sources (consulted 2026-12-05 to 2026-12-20)

GitHub and Terraform (step 1.0c, 2026-12-20)
- GitHub OIDC reference (subject claim formats): https://docs.github.com/en/actions/reference/security/oidc
- GitHub OIDC in AWS: https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws
- GitHub changelog, *Immutable subject claims for GitHub Actions OIDC tokens* (2026-04-23): https://github.blog/changelog/2026-04-23-immutable-subject-claims-for-github-actions-oidc-tokens
- GitHub deployment environments: https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments
- Terraform `removed` block: https://developer.hashicorp.com/terraform/language/resources/syntax#removing-resources
- Terraform AWS provider, `aws_ssm_parameter` (`value`, `value_wo`): https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/ssm_parameter
- HashiCorp, *Terraform 1.11 brings ephemeral values to managed resources with write-only arguments*: https://www.hashicorp.com/blog/terraform-1-11-ephemeral-values-managed-resources-write-only-arguments
- Slack, security best practices (rotating credentials): https://docs.slack.dev/authentication/best-practices-for-security


AWS — AgentCore and Bedrock
- AgentCore pricing: https://aws.amazon.com/bedrock/agentcore/pricing/
- AgentCore Runtime, supported language runtimes (direct code deploy): https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-code-deploy-supported-runtimes.html
- AgentCore Runtime, inbound auth (IAM SigV4 or JWT, not both): https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-oauth.html
- `InvokeAgentRuntime` API reference: https://docs.aws.amazon.com/bedrock-agentcore/latest/APIReference/API_InvokeAgentRuntime.html
- Amazon Bedrock pricing: https://aws.amazon.com/bedrock/pricing/
- Claude Opus 5.5 available on AWS (launch post): https://aws.amazon.com/blogs/machine-learning/claude-opus-5-5-is-now-available-on-aws/
- AWS Lambda, Python 3.14 runtime: https://aws.amazon.com/about-aws/whats-new/2025/11/aws-lambda-python-314

AWS — cost control
- Budgets, configuring budget actions: https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-controls.html
- Budgets, blocking Amazon Bedrock with an AI budget: https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-action-block-bedrock.html

AWS — verified at implementation (2026-12-14)
- AgentCore direct code deployment for Python: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-get-started-code-deploy-python.html
- AgentCore asynchronous and long-running agents: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-long-run.html
- IAM permissions for AgentCore Runtime: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-permissions.html
- Lambda function URL access control: https://docs.aws.amazon.com/lambda/latest/dg/urls-auth.html
- Secondary: AWS Cloud Operations blog, managing cost overruns part 2 (budget IAM action detached at the next period): https://aws.amazon.com/blogs/mt/manage-cost-overruns-part-2/

Terraform
- `aws_bedrockagentcore_agent_runtime` resource (code configuration, `PYTHON_3_14`, lifecycle): https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/bedrockagentcore_agent_runtime
- S3 backend (`use_lockfile`; DynamoDB locking deprecated): https://developer.hashicorp.com/terraform/language/backend/s3

Slack
- Events API (3-second ack, retries, retry headers): https://docs.slack.dev/apis/events-api/
- Verifying requests from Slack (v0 HMAC-SHA256 signature, 5-minute tolerance): https://docs.slack.dev/authentication/verifying-requests-from-slack/
- `chat.postMessage` (`text` as notification fallback with `blocks`; 2026-12-20): https://docs.slack.dev/reference/methods/chat.postMessage/
- Markdown block (standard Markdown, 12,000 characters per payload; 2026-12-20): https://docs.slack.dev/reference/block-kit/blocks/markdown-block/
- Context block (up to 10 elements; 2026-12-20): https://docs.slack.dev/reference/block-kit/blocks/context-block/

Secondary sources (community; used for cost estimates, not as authority)
- AgentCore pricing, costs that bill while the agent idles (AWS Builder Center): https://builder.aws.com/content/3KC60kJzFVDfHVxJ5CNecLZVPmA/amazon-bedrock-agentcore-pricing-hidden-costs-that-bill-while-your-agent-idles
- Opus 5.5 Bedrock price tracker: https://custom.typingmind.com/tools/estimate-llm-usage-costs/amazon-bedrock/global-anthropic-claude-opus-5-5
- Bedrock on free-tier accounts (AWS re:Post): https://repost.aws/questions/QUVWlefPDYTwWener8kkHmcw/request-to-enable-amazon-bedrock-foundation-models-for-my-free-tier-account
