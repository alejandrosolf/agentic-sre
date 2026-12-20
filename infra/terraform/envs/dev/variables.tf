variable "budget_email" {
  description = "Email for the AWS Budget alerts. terraform.tfvars locally, the TF_VAR_BUDGET_EMAIL secret in CI."
  type        = string
  sensitive   = true # plans are posted as comments on a public repo
}

variable "agent_model_id" {
  type    = string
  default = "claude-opus-5-5"
}

variable "agent_effort" {
  type    = string
  default = "high"
}

# Claude Console workload identity federation (ADR-0006). These ids are not secrets.
variable "anthropic_organization_id" {
  type = string
}

variable "anthropic_federation_rule_id" {
  type = string
}

variable "anthropic_service_account_id" {
  type = string
}

variable "anthropic_workspace_id" {
  type    = string
  default = "wrkspc_019f5WhATqR9LSayGCqQjBp5"
}
