"""Slack bridge: signature check, Slack event filtering, Runtime invocation."""

import hashlib
import hmac
import json
from types import SimpleNamespace

import pytest

from agentic_sre.entrypoints.slack_bridge import handler as bridge

SECRET = "test-secret"  # noqa: S105 (fake signing secret)
NOW = 1_800_000_000
REAL_SIGNING_SECRET = bridge.signing_secret


def sign(body: str, ts: int = NOW) -> str:
    digest = hmac.new(SECRET.encode(), f"v0:{ts}:{body}".encode(), hashlib.sha256).hexdigest()
    return f"v0={digest}"


def test_signature_valid_wrong_and_stale() -> None:
    body = '{"a":1}'
    assert bridge.valid_signature(SECRET, str(NOW), body, sign(body), NOW + 10)
    assert not bridge.valid_signature(SECRET, str(NOW), body + " ", sign(body), NOW)
    assert not bridge.valid_signature(SECRET, str(NOW), body, sign(body), NOW + 301)
    assert not bridge.valid_signature(SECRET, "", body, sign(body), NOW)


def test_session_id_meets_runtime_minimum() -> None:
    assert len(bridge.session_id("T1", "C1", "1.2")) == 33
    assert bridge.session_id("T0AB", "C0CD", "1765700000.123456") == (
        "slack-T0AB-C0CD-1765700000.123456"
    )


class FakeClients:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, service: str):
        return SimpleNamespace(
            invoke=lambda **kw: self.calls.append(("lambda", kw)),
            invoke_agent_runtime=lambda **kw: self.calls.append(("agentcore", kw)),
        )


@pytest.fixture
def clients(monkeypatch) -> FakeClients:
    fake = FakeClients()
    monkeypatch.setattr(bridge.boto3, "client", fake)
    monkeypatch.setattr(bridge, "signing_secret", lambda refresh=False: SECRET)
    monkeypatch.setattr(bridge.time, "time", lambda: NOW)
    monkeypatch.setenv("AGENT_RUNTIME_ARN", "arn:aws:bedrock-agentcore:us-east-1:1:runtime/x")
    return fake


def slack_request(payload: dict, **extra_headers: str) -> dict:
    body = json.dumps(payload)
    headers = {"x-slack-request-timestamp": str(NOW), "x-slack-signature": sign(body)}
    return {"headers": headers | extra_headers, "body": body}


CONTEXT = SimpleNamespace(invoked_function_arn="arn:aws:lambda:us-east-1:1:function:bridge")
MENTION = {
    "type": "event_callback",
    "team_id": "T0AB",
    "event": {
        "type": "app_mention",
        "channel": "C0CD",
        "ts": "1765700000.000100",
        "text": "<@U0BOT> why is checkout slow?",
    },
}


def test_rejects_bad_signature(clients) -> None:
    req = slack_request(MENTION)
    req["headers"]["x-slack-signature"] = "v0=bad"
    assert bridge.handler(req, CONTEXT) == {"statusCode": 401}
    assert clients.calls == []


def test_rotated_secret_is_reloaded_once(clients, monkeypatch) -> None:
    """Cached secret is stale after a rotation in SSM: the bridge reloads it and accepts Slack."""
    reads = []
    ssm = SimpleNamespace(
        get_parameter=lambda **kw: reads.append(kw) or {"Parameter": {"Value": SECRET}}
    )
    monkeypatch.setattr(
        bridge.boto3, "client", lambda service: ssm if service == "ssm" else clients(service)
    )
    monkeypatch.setattr(bridge, "signing_secret", REAL_SIGNING_SECRET)
    monkeypatch.setattr(bridge, "_signing_secret", "old-secret")
    monkeypatch.setenv("SLACK_SIGNING_SECRET_PARAM", "/agentic-sre/slack/signing-secret")

    req = slack_request({"type": "url_verification", "challenge": "c"})
    assert bridge.handler(req, CONTEXT) == {"statusCode": 200, "body": "c"}
    assert len(reads) == 1  # one reload, then served from the cache
    assert bridge.handler(req, CONTEXT) == {"statusCode": 200, "body": "c"}
    assert len(reads) == 1


def test_url_verification(clients) -> None:
    req = slack_request({"type": "url_verification", "challenge": "abc"})
    assert bridge.handler(req, CONTEXT) == {"statusCode": 200, "body": "abc"}


def test_retry_and_bot_messages_are_dropped(clients) -> None:
    assert (
        bridge.handler(slack_request(MENTION, **{"x-slack-retry-num": "1"}), CONTEXT)["statusCode"]
        == 200
    )
    bot = {**MENTION, "event": {**MENTION["event"], "bot_id": "B1"}}
    bridge.handler(slack_request(bot), CONTEXT)
    assert clients.calls == []


def test_mention_dispatches_then_invokes_runtime(clients) -> None:
    assert bridge.handler(slack_request(MENTION), CONTEXT) == {"statusCode": 200}
    [(service, call)] = clients.calls
    assert service == "lambda" and call["InvocationType"] == "Event"

    bridge.handler(json.loads(call["Payload"]), CONTEXT)
    service, call = clients.calls[1]
    assert service == "agentcore"
    assert call["runtimeSessionId"] == "slack-T0AB-C0CD-1765700000.000100"
    assert json.loads(call["payload"]) == {
        "prompt": "why is checkout slow?",
        "channel": "C0CD",
        "thread_ts": "1765700000.000100",
    }
