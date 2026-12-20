# Slack secrets (ADR-0005). SSM SecureString parameters created and set only with the AWS CLI
# (docs/setup-walking-skeleton.md). Terraform does not manage them: refreshing a managed
# aws_ssm_parameter stores the decrypted value in the state, even with ignore_changes.
locals {
  slack_signing_secret_param = "/agentic-sre/slack/signing-secret"
  slack_bot_token_param      = "/agentic-sre/slack/bot-token"
  ssm_param_arn              = "arn:aws:ssm:${local.region}:${local.account_id}:parameter"
}

# Stop managing the parameters that earlier versions created; the parameters themselves stay.
removed {
  from = aws_ssm_parameter.slack_signing_secret
  lifecycle {
    destroy = false
  }
}

removed {
  from = aws_ssm_parameter.slack_bot_token
  lifecycle {
    destroy = false
  }
}
