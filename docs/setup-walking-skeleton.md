# Setup: walking skeleton (steps 1.0b and 1.0c)

Deploys the path Slack @mention → Lambda bridge → AgentCore Runtime (Opus 5.6 through the Claude
API) → answer in the thread. Design: ADR-0005 and ADR-0006. Every `terraform apply` creates billed
AWS resources: run it yourself, after reading the plan.

## 0. Prerequisites

- AWS CLI signed in: `aws login --profile agentic-sre`, then `export AWS_PROFILE=agentic-sre`.
  If Terraform cannot read the `aws login` session, add
  `credential_process = aws configure export-credentials --profile agentic-sre --format process`
  to a second profile and use that one.
- Terraform ≥ 1.10, `uv`, `zip`.
- A Slack app created from [`infra/slack/manifest.yaml`](../infra/slack/manifest.yaml) in a free
  workspace, installed to the workspace.
- A Claude Console workspace (`wrkspc_019f5WhATqR9LSayGCqQjBp5`) with prepaid credits and a spend
  limit. Its STS token issuer for this AWS account is already registered.

## 1. Bootstrap stack (once)

```sh
cd infra/terraform/bootstrap
terraform init
terraform apply          # state bucket + GitHub OIDC provider and CI roles; state stays local here
terraform output -raw state_bucket
```

From step 1.0c on, the dev stack is applied by CI (section 7); steps 3–4 describe the first
deploy and the CLI fallback.

## 2. Federation rule in the Claude Console

The Runtime has no API key. It trades a token signed by AWS STS for a short-lived Claude API
token. Claude accepts the trade only if a **federation rule** matches the token. Three Console
resources are involved, and the **Connect workload** wizard creates all three in one flow:

| Resource | Id prefix | What it is |
|---|---|---|
| Federation issuer | `fdis_` | Trusts tokens from this AWS account's STS issuer URL |
| Service account | `svac_` | The identity the Runtime acts as in Claude |
| Federation rule | `fdrl_` | Maps "token for role X, audience Y" to that service account and a workspace |

The IAM role does not need to exist yet. The rule only compares the role ARN as text, and
Terraform creates the role in step 3.

**2.1 AWS side (already done on this account).** Outbound web identity federation is enabled. Its
issuer URL is under **IAM → Account settings → Outbound web identity federation**, and looks like
`https://<uuid>.tokens.sts.global.api.aws`. Terraform gives the Runtime role
`sts:GetWebIdentityToken`, limited to the audience `https://api.anthropic.com`.

**2.2 Wizard.** Open `https://platform.claude.com/keys/workload-identity`, choose **Connect
workload**, then the **AWS** tile.

| Field | Value |
|---|---|
| Issuer URL | The STS issuer URL from 2.1, exactly. If an issuer already exists from an earlier attempt, reuse it |
| Subject (role ARN) | `arn:aws:iam::<account-id>:role/agentic-sre-runtime`, exact, with no trailing `*`. A trailing `*` turns it into a prefix match. User ARNs are rejected |
| Audience | `https://api.anthropic.com` |
| Workspace | The `agentic-sre` workspace (`wrkspc_019f5WhATqR9LSayGCqQjBp5`) only |
| Scope | Keep the default `workspace:developer` |
| Token lifetime | Keep the default (600 s) |

Optionally, use **Verify issuer** to check the issuer before anything is created. At the end the
wizard waits 15 minutes for a test exchange. It will not happen yet, because the Runtime does not
exist. That is fine: the resources stay, and the test can be re-run later from the rule's page.

**2.3 Workspace membership.** A new service account belongs only to the *default* workspace. If
the wizard did not add it to the `agentic-sre` workspace, add it there as a member. Otherwise the
token exchange is refused.

**2.4 Write down the ids** for `terraform.tfvars`. None of them is a secret.

| Variable | Prefix | Where |
|---|---|---|
| `anthropic_federation_rule_id` | `fdrl_` | Shown by the wizard; also on the rule's detail page |
| `anthropic_service_account_id` | `svac_` | Shown by the wizard |
| `anthropic_organization_id` | UUID | Console organization settings |
| `anthropic_workspace_id` | `wrkspc_` | Already the default in `variables.tf` |

If an exchange fails later, look on the **authentication history** tab
(`https://platform.claude.com/keys/workload-identity?tab=history`). It shows why each request was
denied.

## 3. Package and deploy the dev stack

```sh
./scripts/package.sh     # dist/runtime.zip (Linux arm64 wheels) and dist/bridge.zip
cd infra/terraform/envs/dev
cp terraform.tfvars.example terraform.tfvars   # fill in the ids from step 2 and the budget email
terraform init -backend-config="bucket=<state_bucket from step 1>"
terraform plan
terraform apply
terraform output -raw slack_events_url
```

The first apply fails on `aws_cloudwatch_log_group.runtime` with `ResourceAlreadyExistsException`:
AgentCore creates the Runtime's log group itself while it creates the Runtime. Import it once, so
Terraform manages its 3-day retention, then apply again:

```sh
terraform import aws_cloudwatch_log_group.runtime \
  "/aws/bedrock-agentcore/runtimes/$(terraform state show -no-color aws_bedrockagentcore_agent_runtime.agent \
  | awk -F'"' '/agent_runtime_id/ {print $2}')-DEFAULT"
terraform apply
```

After a code change, CI rebuilds the zips and applies on merge to `main`. The zips are
reproducible, so only a real change creates a new S3 object version, which redeploys the Runtime
and the Lambda.

## 4. Slack secrets in SSM

Terraform does not manage these parameters: refreshing a managed `aws_ssm_parameter` stores the
decrypted value in the state. They are created and set only with the CLI (`--overwrite` creates or
updates), without leaving the values in the shell history:

```sh
read -rs SECRET   # paste the Signing Secret (Basic Information), then Enter
aws ssm put-parameter --overwrite --type SecureString \
  --name /agentic-sre/slack/signing-secret --value "$SECRET"
read -rs SECRET   # paste the Bot User OAuth Token (xoxb-…, OAuth & Permissions)
aws ssm put-parameter --overwrite --type SecureString \
  --name /agentic-sre/slack/bot-token --value "$SECRET"
unset SECRET
```

Set them **before** step 5. Both take effect without a redeploy: the Runtime reads the bot token
on every answer, and the bridge reloads the signing secret once when a signature does not match
the cached one.

To rotate: the Signing Secret is regenerated in **Basic Information → App Credentials**. The bot
token is replaced with **OAuth & Permissions → Revoke All OAuth Tokens** followed by reinstalling
the app, which issues a new `xoxb-` token. Then set the new values as above.

## 5. Connect Slack

1. Slack app → **Event Subscriptions** → Request URL = `slack_events_url`. Slack sends a
   `url_verification` challenge, and it shows **Verified** once the bridge checks the signature.
2. Confirm the bot event `app_mention` is subscribed and save. Reinstall the app if Slack asks.
3. Invite the bot to a test channel: `/invite @agentic-sre`.

## 6. End-to-end test

Mention the bot: `@agentic-sre what can you do?`. A "Thinking…" message appears in the thread
after 2–3 s and is replaced by the answer.

To debug, tail the logs:

```sh
aws logs tail /aws/lambda/agentic-sre-slack-bridge --since 10m
aws logs tail /aws/bedrock-agentcore/runtimes/<runtime-id>-DEFAULT --since 10m
```

The Runtime logs `model finished: stop_reason=… seconds=… input_tokens=… output_tokens=…` for every
model answer; any stop reason other than `end_turn` means the answer was not shown.

## Budget action

At 100 % of the US$5 monthly budget, AWS Budgets attaches `agentic-sre-budget-deny-model` to the
Runtime role, and the bot answers "Monthly budget limit reached." Billing data lags by hours.

- **Automatic reset:** if nothing is done, the policy is detached at the start of the next budget
  period.
- **Reset by hand** (after finding the cause): reverse the action.

  ```sh
  aws budgets describe-budget-actions-for-budget --account-id <account-id> \
    --budget-name agentic-sre-monthly
  aws budgets execute-budget-action --account-id <account-id> \
    --budget-name agentic-sre-monthly --action-id <action-id> \
    --execution-type REVERSE_BUDGET_ACTION
  ```

Model spend goes through the Claude API, which Anthropic bills, so this budget cannot see it. The
Console credits and the workspace spend limit cap it. When either is reached, the bot gives the
same answer.

## 7. CI (step 1.0c)

Workflows: [`terraform.yml`](../.github/workflows/terraform.yml) and
[`tf-destroy.yml`](../.github/workflows/tf-destroy.yml). Pull requests that touch the dev stack,
`src/`, the lockfile or the packaging script get a plan as a single comment, updated on every push.
A merge to `main` applies. Credentials come from GitHub OIDC (roles in the bootstrap stack); no AWS
key is stored in GitHub.

Repository settings, once:

- Variables `TF_VAR_ANTHROPIC_ORGANIZATION_ID`, `TF_VAR_ANTHROPIC_FEDERATION_RULE_ID`,
  `TF_VAR_ANTHROPIC_SERVICE_ACCOUNT_ID` (not secrets).
- Secret `TF_VAR_BUDGET_EMAIL`: `gh secret set TF_VAR_BUDGET_EMAIL`.
- Environment `dev-destroy`, with yourself as required reviewer and deployments limited to
  protected branches.

## Teardown

Run **Actions → tf-destroy → Run workflow** on `main`, type `dev`, then approve the job when it
waits for the `dev-destroy` environment. It destroys the dev stack only. The SSM parameters and the
bootstrap stack stay; to remove everything:

```sh
aws ssm delete-parameters --names /agentic-sre/slack/signing-secret /agentic-sre/slack/bot-token
# empty the versioned state bucket first:
cd infra/terraform/bootstrap && terraform destroy
```

## Sources (consulted 2026-12-13 to 2026-12-20)

- GitHub OIDC with AWS (trust policy, `sub` claim per event and environment): https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws
- GitHub deployment environments (required reviewers, deployment branches): https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments
- Slack, rotating app credentials and revoking tokens: https://docs.slack.dev/authentication/best-practices-for-security

- Claude workload identity federation (issuer, service account, rule, workspace scoping): https://platform.claude.com/docs/en/manage-claude/workload-identity-federation
- Claude workload identity federation with AWS: https://platform.claude.com/docs/en/manage-claude/wif-providers/aws
- AgentCore direct code deployment for Python (zip layout, arm64 wheels, permissions): https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-get-started-code-deploy-python.html
- AgentCore asynchronous and long-running agents (`HealthyBusy`, async tasks): https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-long-run.html
- IAM permissions for AgentCore Runtime (execution role, trust policy): https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-permissions.html
- IAM outbound identity federation (`sts:GetWebIdentityToken`, condition keys): https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_providers_outbound_getting_started.html
- Lambda function URL access control (auth type `NONE` needs `InvokeFunctionUrl` and `InvokeFunction`): https://docs.aws.amazon.com/lambda/latest/dg/urls-auth.html
- AWS Budgets actions: https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-controls.html
- Terraform AWS provider 6.75.0 schemas (`aws_bedrockagentcore_agent_runtime`, `aws_budgets_budget_action`, `aws_lambda_permission`), checked with `terraform providers schema`.
- Secondary: AWS Cloud Operations blog, managing cost overruns part 2 (budget IAM action detached at the next period): https://aws.amazon.com/blogs/mt/manage-cost-overruns-part-2/
