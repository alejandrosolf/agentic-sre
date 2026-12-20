"""Slack bridge Lambda behind a Function URL (ADR-0005).

Slack call: verify the signature, answer url_verification, drop retries and bot messages, re-invoke
this function asynchronously and ack at once (Slack wants a 200 within 3 s).
Async self-invoke: call the AgentCore Runtime with a session id derived from the thread.
Only stdlib and boto3, both in the Lambda runtime, so the zip holds just this package.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import time

import boto3

MAX_SKEW_SECONDS = 300
MIN_SESSION_ID_LENGTH = 33  # AgentCore runtimeSessionId minimum
MENTION = re.compile(r"<@[A-Z0-9]+>\s*")

_signing_secret: str | None = None


def signing_secret(refresh: bool = False) -> str:
    global _signing_secret
    if _signing_secret is None or refresh:
        ssm = boto3.client("ssm")
        param = ssm.get_parameter(
            Name=os.environ["SLACK_SIGNING_SECRET_PARAM"], WithDecryption=True
        )
        _signing_secret = param["Parameter"]["Value"]
    return _signing_secret


def valid_signature(secret: str, timestamp: str, body: str, signature: str, now: float) -> bool:
    if not timestamp.isdigit() or abs(now - int(timestamp)) > MAX_SKEW_SECONDS:
        return False
    base = f"v0:{timestamp}:{body}".encode()
    expected = "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def session_id(team: str, channel: str, thread_ts: str) -> str:
    return f"slack-{team}-{channel}-{thread_ts}".ljust(MIN_SESSION_ID_LENGTH, "0")


def handle_slack(event: dict, context) -> dict:
    headers = event.get("headers") or {}  # Function URLs lowercase header names
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode()
    request = (
        headers.get("x-slack-request-timestamp", ""),
        body,
        headers.get("x-slack-signature", ""),
        time.time(),
    )
    # A failure may mean the secret was rotated in SSM since this environment cached it.
    if not (
        valid_signature(signing_secret(), *request)
        or valid_signature(signing_secret(refresh=True), *request)
    ):
        return {"statusCode": 401}
    if "x-slack-retry-num" in headers:  # first delivery was already acked and dispatched
        return {"statusCode": 200}

    payload = json.loads(body)
    if payload.get("type") == "url_verification":
        return {"statusCode": 200, "body": payload["challenge"]}

    slack_event = payload.get("event") or {}
    if slack_event.get("type") == "app_mention" and not slack_event.get("bot_id"):
        boto3.client("lambda").invoke(
            FunctionName=context.invoked_function_arn,
            InvocationType="Event",
            Payload=json.dumps({"slack_event": slack_event, "team_id": payload.get("team_id")}),
        )
    return {"statusCode": 200}


def handle_mention(team: str, slack_event: dict) -> None:
    channel = slack_event["channel"]
    thread_ts = slack_event.get("thread_ts") or slack_event["ts"]
    boto3.client("bedrock-agentcore").invoke_agent_runtime(
        agentRuntimeArn=os.environ["AGENT_RUNTIME_ARN"],
        runtimeSessionId=session_id(team, channel, thread_ts),
        contentType="application/json",
        payload=json.dumps(
            {
                "prompt": MENTION.sub("", slack_event.get("text", "")).strip(),
                "channel": channel,
                "thread_ts": thread_ts,
            }
        ),
    )


def handler(event: dict, context) -> dict | None:
    if "slack_event" in event:
        handle_mention(event.get("team_id") or "team", event["slack_event"])
        return None
    return handle_slack(event, context)
