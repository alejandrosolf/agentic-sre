"""Runtime entrypoint: budget-denial detection and model auth selection."""

import anthropic
import httpx
from botocore.exceptions import ClientError

from agentic_sre.adapters.models.anthropic import build_model
from agentic_sre.entrypoints.agentcore_app import is_budget_denial


def api_error(cls, status: int, message: str):
    response = httpx.Response(status, request=httpx.Request("POST", "https://api.anthropic.com"))
    return cls(message, response=response, body=None)


def test_budget_denials_are_recognized() -> None:
    assert is_budget_denial(api_error(anthropic.PaymentRequiredError, 402, "payment required"))
    assert is_budget_denial(
        api_error(anthropic.BadRequestError, 400, "Your credit balance is too low")
    )
    sts = ClientError({"Error": {"Code": "AccessDenied", "Message": "x"}}, "GetWebIdentityToken")
    try:
        raise RuntimeError("wrapped") from sts
    except RuntimeError as wrapped:
        assert is_budget_denial(wrapped)


def test_other_errors_are_not_budget_denials() -> None:
    assert not is_budget_denial(api_error(anthropic.BadRequestError, 400, "bad schema"))
    assert not is_budget_denial(api_error(anthropic.PermissionDeniedError, 403, "forbidden"))
    assert not is_budget_denial(ValueError("boom"))


def test_build_model_uses_federation_only_when_configured(monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.delenv("ANTHROPIC_FEDERATION_RULE_ID", raising=False)
    assert build_model("claude-opus-5-5", "high").client.credentials is None

    monkeypatch.setenv("ANTHROPIC_FEDERATION_RULE_ID", "fdrl_test")
    monkeypatch.setenv("ANTHROPIC_ORGANIZATION_ID", "org_test")
    model = build_model("claude-opus-5-5", "high")
    assert isinstance(model.client.credentials, anthropic.WorkloadIdentityCredentials)
    assert model.config["params"] == {"output_config": {"effort": "high"}}
