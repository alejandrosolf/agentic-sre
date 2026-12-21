"""Minimal Slack publisher (streaming and task cards come in phase 4)."""

import json
import urllib.request


def call(token: str, method: str, **fields) -> dict:
    """Calls a Slack Web API method with a JSON body and returns the response."""
    req = urllib.request.Request(
        f"https://slack.com/api/{method}",
        data=json.dumps(fields).encode(),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
        },
    )
    with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 (fixed https URL)
        body = json.load(resp)
    if not body.get("ok"):  # Slack returns HTTP 200 with ok=false on errors
        raise RuntimeError(f"{method} failed: {body.get('error')}")
    return body
