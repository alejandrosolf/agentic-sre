# Bootstrap stack (ADR-0005): the S3 bucket that holds the state of the other stacks.
# Local state on purpose; applied and destroyed only from the CLI.
# The GitHub OIDC roles for CI are added here in step ci/tf-plan-apply.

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

output "state_bucket" {
  value = aws_s3_bucket.state.bucket
}
