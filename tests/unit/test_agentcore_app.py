"""Runtime entrypoint: answer flow, budget-denial detection and model auth selection."""

import asyncio

import anthropic
import httpx
from botocore.exceptions import ClientError

from agentic_sre.adapters.models.anthropic import build_model
from agentic_sre.entrypoints import agentcore_app as rt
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
    assert build_model("claude-opus-5-6", "high").client.credentials is None

    monkeypatch.setenv("ANTHROPIC_FEDERATION_RULE_ID", "fdrl_test")
    monkeypatch.setenv("ANTHROPIC_ORGANIZATION_ID", "org_test")
    model = build_model("claude-opus-5-6", "high")
    assert isinstance(model.client.credentials, anthropic.WorkloadIdentityCredentials)
    assert model.config["params"] == {"output_config": {"effort": "high"}}


class FakeResult:
    metrics = type("M", (), {"accumulated_usage": {"inputTokens": 1, "outputTokens": 2}})()

    def __init__(self, stop_reason: str) -> None:
        self.stop_reason = stop_reason

    def __str__(self) -> str:
        return " the answer "


class FakeAgent:
    def __init__(self, error: Exception | None = None, stop_reason: str = "end_turn") -> None:
        self.error = error
        self.stop_reason = stop_reason

    async def invoke_async(self, prompt: str) -> FakeResult:
        if self.error:
            raise self.error
        return FakeResult(self.stop_reason)


def run_answer(monkeypatch, agent: FakeAgent, reject_blocks: bool = False) -> list[tuple]:
    calls = []

    def fake_call(token, method, **fields):
        calls.append((method, fields))
        if reject_blocks and "blocks" in fields:
            raise RuntimeError("chat.postMessage failed: invalid_blocks")
        return {"ok": True, "ts": "999.1"}

    monkeypatch.setenv("AGENT_MODEL_ID", "claude-test")
    monkeypatch.setenv("AGENT_EFFORT", "high")
    monkeypatch.setattr(rt, "slack_token", lambda: "xoxb-test")
    monkeypatch.setattr(rt.slack, "call", fake_call)
    monkeypatch.setattr(rt, "make_agent", lambda model_id, effort: agent)
    asyncio.run(rt.answer("hi", "C1", "1.2"))
    return calls


def test_answer_is_a_new_reply_with_a_footer(monkeypatch) -> None:
    calls = run_answer(monkeypatch, FakeAgent())
    assert calls[0] == (
        "chat.postMessage",
        {"channel": "C1", "thread_ts": "1.2", "text": rt.THINKING_MESSAGE},
    )
    method, reply = calls[1]
    assert method == "chat.postMessage" and reply["thread_ts"] == "1.2"
    assert reply["text"] == "the answer"
    answer_block, footer_block = reply["blocks"]
    assert answer_block == {"type": "markdown", "text": "the answer"}
    assert footer_block["elements"][0]["text"].startswith("claude-test (high) · 1/2 tokens · ")
    assert calls[2] == (
        "chat.update",
        {"channel": "C1", "ts": "999.1", "text": rt.NO_TOOLS_MESSAGE},
    )


def test_budget_denial_is_the_reply(monkeypatch) -> None:
    denied = api_error(anthropic.PaymentRequiredError, 402, "payment required")
    method, reply = run_answer(monkeypatch, FakeAgent(denied))[1]
    assert method == "chat.postMessage" and reply["text"] == rt.BUDGET_MESSAGE
    assert "tokens" not in reply["blocks"][1]["elements"][0]["text"]


def test_a_refusal_never_shows_the_partial_text(monkeypatch) -> None:
    _, reply = run_answer(monkeypatch, FakeAgent(stop_reason="refusal"))[1]
    assert reply["text"] == rt.INCOMPLETE_MESSAGE
    assert "1/2 tokens" in reply["blocks"][1]["elements"][0]["text"]


def test_rejected_blocks_fall_back_to_plain_text(monkeypatch) -> None:
    calls = run_answer(monkeypatch, FakeAgent(), reject_blocks=True)
    assert calls[2] == (
        "chat.postMessage",
        {"channel": "C1", "thread_ts": "1.2", "text": "the answer"},
    )
    assert calls[3][0] == "chat.update"
