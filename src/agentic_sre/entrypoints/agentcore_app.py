"""AgentCore Runtime entrypoint for the walking skeleton (ADR-0005, ADR-0006).

The Slack bridge invokes it with {"prompt", "channel", "thread_ts"}. It acknowledges at once and
answers in the Slack thread from a background task, so the bridge never waits for the model. The
answer is a new thread reply with a footer, so Slack notifies when it is ready; the first message
is where tool calls will be listed.
"""

import asyncio
import logging
import os
import time

import anthropic
import boto3
from bedrock_agentcore.runtime import BedrockAgentCoreApp
from botocore.exceptions import ClientError
from strands import Agent

from agentic_sre.adapters.models.anthropic import build_model
from agentic_sre.adapters.publishers import slack

log = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are agentic-sre, an AI assistant for AWS incident response, answering in a Slack thread. "
    "You have no tools yet: answer briefly in English and say so if a question needs live data."
)
THINKING_MESSAGE = ":hourglass_flowing_sand: Thinking…"
NO_TOOLS_MESSAGE = "No tools used."
BUDGET_MESSAGE = "Monthly budget limit reached."
ERROR_MESSAGE = "Sorry, something went wrong while answering. The error was logged."
INCOMPLETE_MESSAGE = "The model stopped before finishing its answer, so it is not shown."
BUDGET_HINTS = ("credit balance", "spend limit", "usage limit")

app = BedrockAgentCoreApp()
_tasks: set[asyncio.Task] = set()  # keeps background tasks referenced until they finish


def is_budget_denial(exc: BaseException | None) -> bool:
    """True when the model call was blocked by a spend limit or the AWS budget action."""
    while exc is not None:
        # a 403 is not here: it also means a misconfigured federation rule
        if isinstance(exc, anthropic.PaymentRequiredError):
            return True
        if isinstance(exc, anthropic.BadRequestError) and any(
            h in str(exc).lower() for h in BUDGET_HINTS
        ):
            return True
        # the budget action denies sts:GetWebIdentityToken to the Runtime role
        if isinstance(exc, ClientError) and "AccessDenied" in exc.response["Error"]["Code"]:
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def slack_token() -> str:
    ssm = boto3.client("ssm")
    param = ssm.get_parameter(Name=os.environ["SLACK_BOT_TOKEN_PARAM"], WithDecryption=True)
    return param["Parameter"]["Value"]


def make_agent(model_id: str, effort: str) -> Agent:
    return Agent(
        model=build_model(model_id, effort),
        system_prompt=SYSTEM_PROMPT,
        callback_handler=None,
    )


def footer(model_id: str, effort: str, seconds: float, usage: dict | None) -> str:
    parts = [f"{model_id} ({effort})"]
    if usage:
        parts.append(f"{usage['inputTokens']}/{usage['outputTokens']} tokens")  # in/out
    parts.append(f"{seconds:.1f} s")
    return " · ".join(parts)


@app.async_task
async def answer(prompt: str, channel: str, thread_ts: str) -> None:
    # Blocking work goes to threads: the first await must come at once so the invocation is acked.
    token = await asyncio.to_thread(slack_token)
    thinking = await asyncio.to_thread(
        slack.call,
        token,
        "chat.postMessage",
        channel=channel,
        thread_ts=thread_ts,
        text=THINKING_MESSAGE,
    )
    model_id, effort = os.environ["AGENT_MODEL_ID"], os.environ.get("AGENT_EFFORT", "high")
    start = time.monotonic()
    usage = None
    try:
        agent = await asyncio.to_thread(make_agent, model_id, effort)
        result = await agent.invoke_async(prompt)
        usage = result.metrics.accumulated_usage
        log.info(
            "model finished: stop_reason=%s seconds=%.1f input_tokens=%s output_tokens=%s",
            result.stop_reason,
            time.monotonic() - start,
            usage["inputTokens"],
            usage["outputTokens"],
        )
        if result.stop_reason == "end_turn":
            text = str(result).strip() or ERROR_MESSAGE  # Slack rejects an empty block
        else:  # e.g. refusal: HTTP 200, but the text is missing or cut short
            text = INCOMPLETE_MESSAGE
    except Exception as exc:
        log.exception("model call failed")
        text = BUDGET_MESSAGE if is_budget_denial(exc) else ERROR_MESSAGE
    # shortcut: 12,000 is Slack's limit for markdown blocks; long diagnoses need splitting (1.4)
    text = text[:12000]
    blocks = [
        {"type": "markdown", "text": text},
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": footer(model_id, effort, time.monotonic() - start, usage),
                }
            ],
        },
    ]
    # the answer goes first: it matters more than relabelling the first message
    reply = {
        "channel": channel,
        "thread_ts": thread_ts,
        "text": text,
    }  # text: notification fallback
    try:
        await asyncio.to_thread(slack.call, token, "chat.postMessage", **reply, blocks=blocks)
    except RuntimeError:  # Slack said ok=false; a network error is not retried (it may have posted)
        log.warning("Slack rejected the blocks, posting plain text", exc_info=True)
        await asyncio.to_thread(slack.call, token, "chat.postMessage", **reply)
    await asyncio.to_thread(
        slack.call, token, "chat.update", channel=channel, ts=thinking["ts"], text=NO_TOOLS_MESSAGE
    )


@app.entrypoint
async def invoke(payload: dict) -> dict:
    task = asyncio.create_task(answer(payload["prompt"], payload["channel"], payload["thread_ts"]))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return {"status": "accepted"}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    app.run()
