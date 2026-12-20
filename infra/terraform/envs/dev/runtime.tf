# AgentCore Runtime, direct code deploy (ADR-0005), Claude API via workload identity federation
# (ADR-0006). The role name must match the Claude Console federation rule.

resource "aws_s3_bucket" "artifacts" {
  bucket = "agentic-sre-artifacts-${local.account_id}"
}

resource "aws_s3_bucket_versioning" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket                  = aws_s3_bucket.artifacts.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Each deploy uploads a new zip version; keep the last 3 old ones for rollback, expire the rest.
resource "aws_s3_bucket_lifecycle_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  rule {
    id     = "expire-old-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days           = 30
      newer_noncurrent_versions = 3
    }
  }
}

resource "aws_s3_object" "runtime_zip" {
  bucket = aws_s3_bucket.artifacts.id
  key    = "runtime/runtime.zip"
  source = "${local.dist}/runtime.zip"
  # not etag: a 34 MB upload is multipart, so S3's etag is never the file's MD5 and would always differ
  source_hash = filemd5("${local.dist}/runtime.zip")
  depends_on  = [aws_s3_bucket_versioning.artifacts] # version_id below needs versioning on
}

resource "aws_iam_role" "runtime" {
  name = "agentic-sre-runtime"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "bedrock-agentcore.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = {
        StringEquals = { "aws:SourceAccount" = local.account_id }
        ArnLike      = { "aws:SourceArn" = "arn:aws:bedrock-agentcore:${local.region}:${local.account_id}:*" }
      }
    }]
  })
}

resource "aws_iam_role_policy" "runtime" {
  role = aws_iam_role.runtime.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogGroup", "logs:DescribeLogStreams"]
        Resource = "arn:aws:logs:${local.region}:${local.account_id}:log-group:/aws/bedrock-agentcore/runtimes/*"
      },
      {
        Effect   = "Allow"
        Action   = ["logs:DescribeLogGroups"]
        Resource = "arn:aws:logs:${local.region}:${local.account_id}:log-group:*"
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "arn:aws:logs:${local.region}:${local.account_id}:log-group:/aws/bedrock-agentcore/runtimes/*:log-stream:*"
      },
      {
        Sid      = "ClaudeApiFederation"
        Effect   = "Allow"
        Action   = "sts:GetWebIdentityToken"
        Resource = "*"
        Condition = {
          "ForAllValues:StringEquals" = { "sts:IdentityTokenAudience" = "https://api.anthropic.com" }
          Null                        = { "sts:IdentityTokenAudience" = "false" }
          NumericLessThanEquals       = { "sts:DurationSeconds" = 900 }
        }
      },
      {
        Effect   = "Allow"
        Action   = "ssm:GetParameter"
        Resource = "${local.ssm_param_arn}${local.slack_bot_token_param}"
      },
    ]
  })
}

resource "aws_bedrockagentcore_agent_runtime" "agent" {
  agent_runtime_name = "agentic_sre"
  role_arn           = aws_iam_role.runtime.arn

  agent_runtime_artifact {
    code_configuration {
      runtime     = "PYTHON_3_14"
      entry_point = ["agentic_sre/entrypoints/agentcore_app.py"]
      code {
        s3 {
          bucket     = aws_s3_bucket.artifacts.id
          prefix     = aws_s3_object.runtime_zip.key
          version_id = aws_s3_object.runtime_zip.version_id # a new zip redeploys the Runtime
        }
      }
    }
  }

  network_configuration {
    network_mode = "PUBLIC"
  }

  lifecycle_configuration = [{
    idle_runtime_session_timeout = 300
    max_lifetime                 = 1800
  }]

  environment_variables = {
    AGENT_MODEL_ID               = var.agent_model_id
    AGENT_EFFORT                 = var.agent_effort
    SLACK_BOT_TOKEN_PARAM        = local.slack_bot_token_param
    ANTHROPIC_ORGANIZATION_ID    = var.anthropic_organization_id
    ANTHROPIC_FEDERATION_RULE_ID = var.anthropic_federation_rule_id
    ANTHROPIC_SERVICE_ACCOUNT_ID = var.anthropic_service_account_id
    ANTHROPIC_WORKSPACE_ID       = var.anthropic_workspace_id
  }

  depends_on = [aws_iam_role_policy.runtime]
}

resource "aws_cloudwatch_log_group" "runtime" {
  name              = "/aws/bedrock-agentcore/runtimes/${aws_bedrockagentcore_agent_runtime.agent.agent_runtime_id}-DEFAULT"
  retention_in_days = 3
}
