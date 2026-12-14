# Slack secrets (ADR-0005). Terraform only creates placeholders; the real values are set with
# `aws ssm put-parameter --overwrite` and never reach the repo or the state.
resource "aws_ssm_parameter" "slack_signing_secret" {
  name  = "/agentic-sre/slack/signing-secret"
  type  = "SecureString"
  value = "placeholder"
  lifecycle {
    ignore_changes = [value]
  }
}

resource "aws_ssm_parameter" "slack_bot_token" {
  name  = "/agentic-sre/slack/bot-token"
  type  = "SecureString"
  value = "placeholder"
  lifecycle {
    ignore_changes = [value]
  }
}
