"""Claude API model adapter (ADR-0006).

Locally the Anthropic SDK reads ANTHROPIC_API_KEY. In the AgentCore Runtime there is no key: when
ANTHROPIC_FEDERATION_RULE_ID is set, the Runtime role's STS web identity token is exchanged for a
short-lived Claude API token (workload identity federation).
"""

import os

import boto3
from anthropic import WorkloadIdentityCredentials
from strands.models.anthropic import AnthropicModel

AUDIENCE = "https://api.anthropic.com"


def sts_web_identity_token() -> str:
    sts = boto3.client("sts")
    return sts.get_web_identity_token(
        Audience=[AUDIENCE], SigningAlgorithm="RS256", DurationSeconds=900
    )["WebIdentityToken"]


def build_model(model_id: str, effort: str, max_tokens: int = 16000) -> AnthropicModel:
    client_args = {}
    if rule_id := os.environ.get("ANTHROPIC_FEDERATION_RULE_ID"):
        client_args["credentials"] = WorkloadIdentityCredentials(
            identity_token_provider=sts_web_identity_token,
            federation_rule_id=rule_id,
            organization_id=os.environ["ANTHROPIC_ORGANIZATION_ID"],
            service_account_id=os.environ.get("ANTHROPIC_SERVICE_ACCOUNT_ID"),
            workspace_id=os.environ.get("ANTHROPIC_WORKSPACE_ID"),
        )
    return AnthropicModel(
        client_args=client_args,
        model_id=model_id,
        max_tokens=max_tokens,
        params={"output_config": {"effort": effort}},
    )
