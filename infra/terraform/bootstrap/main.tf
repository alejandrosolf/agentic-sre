# Bootstrap stack (ADR-0005): the S3 bucket that holds the state of the other stacks, and the
# GitHub OIDC roles CI uses (CI cannot create the identity it logs in with).
# Local state on purpose; applied and destroyed only from the CLI.

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = { source = "hashicorp/aws", version = ">= 6.75" }
  }
}

provider "aws" {
  region = "us-east-1"
  default_tags {
    tags = { project = "agentic-sre" }
  }
}

data "aws_caller_identity" "current" {}

resource "aws_s3_bucket" "state" {
  bucket = "agentic-sre-tfstate-${data.aws_caller_identity.current.account_id}"
}

resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Old state versions are only for recovery; earlier versions also held the Slack secrets
# (ADR-0005), so they must not live forever.
resource "aws_s3_bucket_lifecycle_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    id     = "expire-old-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days           = 30
      newer_noncurrent_versions = 10
    }
  }
}

# --- GitHub OIDC for CI (ADR-0005, step ci/tf-plan-apply) ---

locals {
  # GitHub's immutable subject format (owner and repo ids), the default for repos created after
  # mid-2026: `gh api repos/<owner>/<repo>/actions/oidc/customization/sub` shows the prefix.
  sub    = "repo:alejandrosolf@133622595/agentic-sre@1485278735"
  oidc   = "token.actions.githubusercontent.com"
  ci_arn = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/agentic-sre-ci-*"
}

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://${local.oidc}"
  client_id_list = ["sts.amazonaws.com"]
}

# Trust for one exact OIDC subject list; "sub" is set by GitHub per event or environment.
data "aws_iam_policy_document" "trust" {
  for_each = {
    plan  = ["${local.sub}:pull_request"]
    apply = ["${local.sub}:ref:refs/heads/main", "${local.sub}:environment:dev-destroy"]
  }
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.oidc}:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.oidc}:sub"
      values   = each.value
    }
  }
}

# plan: pull requests, read-only. ReadOnlyAccess covers the state bucket and every resource the
# dev stack reads; plans run with -lock=false, so nothing is written.
resource "aws_iam_role" "ci_plan" {
  name               = "agentic-sre-ci-plan"
  assume_role_policy = data.aws_iam_policy_document.trust["plan"].json
}

resource "aws_iam_role_policy_attachment" "ci_plan" {
  role       = aws_iam_role.ci_plan.name
  policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
}

# apply: main and the protected dev-destroy environment only.
resource "aws_iam_role" "ci_apply" {
  name               = "agentic-sre-ci-apply"
  assume_role_policy = data.aws_iam_policy_document.trust["apply"].json
}

resource "aws_iam_role_policy_attachment" "ci_apply" {
  role       = aws_iam_role.ci_apply.name
  policy_arn = "arn:aws:iam::aws:policy/PowerUserAccess" # everything except IAM and Organizations
}

data "aws_iam_policy_document" "ci_apply" {
  statement {
    sid     = "ProjectIam"
    actions = ["iam:*"]
    resources = [
      "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/agentic-sre-*",
      "arn:aws:iam::${data.aws_caller_identity.current.account_id}:policy/agentic-sre-*",
    ]
  }
  # Managed policies can only be the project's own: no attaching AdministratorAccess to a
  # project role. Inline policies stay possible (the dev stack uses them); ADR-0005 records it.
  statement {
    sid       = "OnlyProjectManagedPolicies"
    effect    = "Deny"
    actions   = ["iam:AttachRolePolicy"]
    resources = ["*"]
    condition {
      test     = "ArnNotLike"
      variable = "iam:PolicyARN"
      values   = ["arn:aws:iam::${data.aws_caller_identity.current.account_id}:policy/agentic-sre-*"]
    }
  }
  statement {
    sid       = "NoSelfEscalation"
    effect    = "Deny"
    actions   = ["iam:*"]
    resources = [local.ci_arn]
  }
  statement {
    sid    = "KeepState"
    effect = "Deny"
    actions = [
      "s3:DeleteBucket", "s3:DeleteObjectVersion", "s3:PutBucketPolicy", "s3:PutBucketVersioning",
      "s3:PutLifecycleConfiguration", "s3:PutBucketPublicAccessBlock",
    ]
    resources = [aws_s3_bucket.state.arn, "${aws_s3_bucket.state.arn}/*"]
  }
}

resource "aws_iam_role_policy" "ci_apply" {
  role   = aws_iam_role.ci_apply.id
  policy = data.aws_iam_policy_document.ci_apply.json
}

output "state_bucket" {
  value = aws_s3_bucket.state.bucket
}

output "ci_role_arns" {
  value = { plan = aws_iam_role.ci_plan.arn, apply = aws_iam_role.ci_apply.arn }
}
