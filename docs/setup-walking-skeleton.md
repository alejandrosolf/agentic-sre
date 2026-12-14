# Setup: walking skeleton (step 1.0b)

Deploys the path Slack @mention → Lambda bridge → AgentCore Runtime (Opus 5.5 through the Claude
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
terraform apply          # creates the state bucket; its state stays local in this folder
terraform output -raw state_bucket
```

## 2. Federation rule in the Claude Console

Create a federation rule for the Runtime role. The Console accepts role ARNs only:

```
arn:aws:iam::<account-id>:role/agentic-sre-runtime
```

Scope it to the workspace above. Write down the organization id, the federation rule id and the
service account id. None of them is a secret.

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

Re-run `./scripts/package.sh` and `terraform apply` after a code change: a new zip creates a new
S3 object version, which redeploys the Runtime and the Lambda.

## 4. Slack secrets in SSM

Terraform created both parameters with a placeholder and ignores their values. Set the real ones
without leaving them in the shell history:

```sh
read -rs SECRET   # paste the Signing Secret (Basic Information), then Enter
aws ssm put-parameter --overwrite --type SecureString \
  --name /agentic-sre/slack/signing-secret --value "$SECRET"
read -rs SECRET   # paste the Bot User OAuth Token (xoxb-…, OAuth & Permissions)
aws ssm put-parameter --overwrite --type SecureString \
  --name /agentic-sre/slack/bot-token --value "$SECRET"
unset SECRET
```

Set them **before** step 5. The Lambda caches the signing secret per execution environment. If it
ran with the placeholder, run `terraform apply -replace=aws_lambda_function.bridge` to reload it.

## 5. Connect Slack

1. Slack app → **Event Subscriptions** → Request URL = `slack_events_url`. Slack sends a
   `url_verification` challenge, and it shows **Verified** once the bridge checks the signature.
2. Confirm the bot event `app_mention` is subscribed and save. Reinstall the app if Slack asks.
3. Invite the bot to a test channel: `/invite @agentic-sre`.

## 6. End-to-end test

Mention the bot: `@agentic-sre what can you do?`. The answer arrives in the thread.

To debug, tail the logs:

```sh
aws logs tail /aws/lambda/agentic-sre-slack-bridge --since 10m
aws logs tail /aws/bedrock-agentcore/runtimes/<runtime-id>-DEFAULT --since 10m
```

The Runtime logs `answered: input_tokens=… output_tokens=…` for every answer.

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

## Teardown

```sh
cd infra/terraform/envs/dev && terraform destroy
# Only to remove everything; empty the versioned state bucket first:
cd ../../bootstrap && terraform destroy
```

## Sources (consulted 2026-12-13 to 2026-12-14)

- AgentCore direct code deployment for Python (zip layout, arm64 wheels, permissions): https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-get-started-code-deploy-python.html
- AgentCore asynchronous and long-running agents (`HealthyBusy`, async tasks): https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-long-run.html
- IAM permissions for AgentCore Runtime (execution role, trust policy): https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-permissions.html
- IAM outbound identity federation (`sts:GetWebIdentityToken`, condition keys): https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_providers_outbound_getting_started.html
- Lambda function URL access control (auth type `NONE` needs `InvokeFunctionUrl` and `InvokeFunction`): https://docs.aws.amazon.com/lambda/latest/dg/urls-auth.html
- AWS Budgets actions: https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-controls.html
- Terraform AWS provider 6.75.0 schemas (`aws_bedrockagentcore_agent_runtime`, `aws_budgets_budget_action`, `aws_lambda_permission`), checked with `terraform providers schema`.
- Secondary: AWS Cloud Operations blog, managing cost overruns part 2 (budget IAM action detached at the next period): https://aws.amazon.com/blogs/mt/manage-cost-overruns-part-2/
