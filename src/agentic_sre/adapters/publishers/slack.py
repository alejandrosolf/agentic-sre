"""Minimal Slack publisher: one message in a thread (streaming and task cards come in phase 4)."""

import json
import urllib.request


def post_message(token: str, channel: str, thread_ts: str, text: str) -> None:
    req = urllib.request.Request(
        "https://slack.com/api/chat.postMessage",
        data=json.dumps({"channel": channel, "thread_ts": thread_ts, "text": text}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 (fixed https URL)
        body = json.load(resp)
    if not body.get("ok"):  # Slack returns HTTP 200 with ok=false on errors
        raise RuntimeError(f"chat.postMessage failed: {body.get('error')}")
