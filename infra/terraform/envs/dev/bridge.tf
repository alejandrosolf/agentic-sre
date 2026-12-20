# Slack bridge Lambda behind a Function URL, no API Gateway (ADR-0005).

locals {
  bridge_name = "agentic-sre-slack-bridge"
}

resource "aws_iam_role" "bridge" {
  name = local.bridge_name
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "bridge" {
  role = aws_iam_role.bridge.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.bridge.arn}:*"
      },
      {
        Effect   = "Allow"
        Action   = "ssm:GetParameter"
        Resource = "${local.ssm_param_arn}${local.slack_signing_secret_param}"
      },
      {
        Effect   = "Allow"
        Action   = "lambda:InvokeFunction" # async self-invoke
        Resource = "arn:aws:lambda:${local.region}:${local.account_id}:function:${local.bridge_name}"
      },
      {
        Effect = "Allow"
        Action = "bedrock-agentcore:InvokeAgentRuntime"
        Resource = [
          aws_bedrockagentcore_agent_runtime.agent.agent_runtime_arn,
          "${aws_bedrockagentcore_agent_runtime.agent.agent_runtime_arn}/*",
        ]
      },
    ]
  })
}

resource "aws_cloudwatch_log_group" "bridge" {
  name              = "/aws/lambda/${local.bridge_name}"
  retention_in_days = 3
}

# No reserved concurrency: this account's concurrency quota is 10, and Lambda keeps 10 unreserved,
# so any reservation is rejected. The quota itself caps the bridge.
resource "aws_lambda_function" "bridge" {
  function_name    = local.bridge_name
  role             = aws_iam_role.bridge.arn
  runtime          = "python3.14"
  architectures    = ["arm64"]
  handler          = "agentic_sre.entrypoints.slack_bridge.handler.handler"
  filename         = "${local.dist}/bridge.zip"
  source_code_hash = filebase64sha256("${local.dist}/bridge.zip")
  timeout          = 30
  memory_size      = 256

  environment {
    variables = {
      SLACK_SIGNING_SECRET_PARAM = local.slack_signing_secret_param
      AGENT_RUNTIME_ARN          = aws_bedrockagentcore_agent_runtime.agent.agent_runtime_arn
    }
  }

  depends_on = [aws_cloudwatch_log_group.bridge]
}

# Auth NONE: Slack cannot sign SigV4. Requests are authenticated in code by the Slack signature.
# Creating a NONE URL adds the public InvokeFunctionUrl + InvokeFunction (via URL only) statements
# to the function policy by itself (seen 2026-12-14), so no aws_lambda_permission is declared.
resource "aws_lambda_function_url" "bridge" {
  function_name      = aws_lambda_function.bridge.function_name
  authorization_type = "NONE"
}

output "slack_events_url" {
  description = "Paste into the Slack app: Event Subscriptions > Request URL."
  value       = aws_lambda_function_url.bridge.function_url
}
