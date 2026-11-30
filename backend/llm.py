# The ONLY file that calls the AI model: sends prompts, returns structured answers.
# Every other module goes through ask_json(). Tests pass a fake client, so they never call the real model.
import json
import os
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from typing import Any

import openai

# Which models to use (NOTES.md). Dated names on purpose: a plain name like "gpt-5.4-mini" can be moved by
# OpenAI to a newer version, which would change results between eval runs. Upgrade by editing these lines.
SMALL_MODEL: str | None = "gpt-5.4-mini-2026-03-17"  # extraction, voting: many calls, cheap and fast
LARGE_MODEL: str | None = "gpt-5.5-2026-04-23"  # grouping, report agent: few calls per report, so it can be stronger


class LLMError(Exception):
    """The model could not give a usable answer. Messages never include the API key."""


# Calls and tokens per model since the last reset_usage(), as reported by OpenAI: for cost estimates.
USAGE: defaultdict[str, Counter] = defaultdict(Counter)


def reset_usage() -> None:
    USAGE.clear()


def _default_client() -> Any:
    # Checked here so a missing key fails at once, without any network call. The key itself is never read
    # or shown by this code: the OpenAI library takes it from the environment (loaded from .env in main.py).
    if not os.environ.get("OPENAI_API_KEY"):
        raise LLMError("no API key: put a line OPENAI_API_KEY=... in the .env file and restart the server")
    return openai.OpenAI()


def list_models(client: Any = None) -> list[str]:
    """Names of the models this account can use. Free (no model is run), so it also checks that the key works."""
    client = client or _default_client()
    try:
        return sorted(model.id for model in client.models.list())
    except openai.AuthenticationError:
        raise LLMError("the API key was rejected: check OPENAI_API_KEY in the .env file") from None
    except openai.OpenAIError as error:
        raise LLMError(f"listing models failed ({type(error).__name__})") from None


def ask_json(
    instructions: str,
    prompt: str,
    schema: dict[str, Any],
    *,
    name: str = "answer",
    model: str | None = None,
    client: Any = None,
) -> dict[str, Any]:
    """Ask the model and return its answer as a dict that follows `schema` (strict structured output).

    instructions: what the model should do (same for every call of one kind).
    prompt: the data for this call (e.g. one review).
    model: defaults to SMALL_MODEL. client: only tests pass one.
    """
    model = model or SMALL_MODEL
    if not model:
        raise LLMError("no model chosen yet: set SMALL_MODEL and LARGE_MODEL in backend/llm.py")
    client = client or _default_client()
    response = _create(client, model=model, instructions=instructions, input=prompt, text=_json_format(name, schema))
    return _answer(response.output)


def run_agent(
    instructions: str,
    conversation: list[Any],
    tools: list[dict[str, Any]],
    schema: dict[str, Any],
    handle_tool: Callable[[str, dict[str, Any]], str],
    *,
    tool_budget: int,
    name: str = "report",
    model: str | None = None,
    client: Any = None,
) -> tuple[dict[str, Any], int]:
    """Let the model call tools until it gives its final answer, a dict that follows `schema`.

    conversation: the input items so far; this function adds every turn to it, so the caller can add feedback
    and call again to continue the same conversation. tools: [{"name", "description", "parameters"}], with
    strict JSON schemas. handle_tool(name, args) runs one tool and returns its result as text.
    tool_budget: at most this many tool calls; then the model must answer. Returns (answer, tool calls made).
    model: defaults to LARGE_MODEL.
    """
    model = model or LARGE_MODEL
    if not model:
        raise LLMError("no model chosen yet: set SMALL_MODEL and LARGE_MODEL in backend/llm.py")
    client = client or _default_client()
    used = 0
    for _ in range(tool_budget + MAX_EXTRA_TURNS):
        response = _create(
            client,
            model=model,
            instructions=instructions,
            input=conversation,
            tools=[{"type": "function", "strict": True, **tool} for tool in tools],
            tool_choice="none" if used >= tool_budget else "auto",
            text=_json_format(name, schema),
            # Nothing is stored at OpenAI, so the model's reasoning is sent back (encrypted) on the next turn.
            include=["reasoning.encrypted_content"],
        )
        conversation.extend(_as_input(item) for item in response.output)
        calls = [item for item in response.output if getattr(item, "type", None) == "function_call"]
        if not calls:
            return _answer(response.output), used
        for call in calls:
            if used >= tool_budget:
                output = json.dumps({"error": "tool budget used up: write your final answer now"})
            else:
                used += 1
                try:
                    args = json.loads(call.arguments)
                except json.JSONDecodeError:
                    output = json.dumps({"error": "the arguments are not valid JSON"})
                else:
                    output = handle_tool(call.name, args)
            conversation.append({"type": "function_call_output", "call_id": call.call_id, "output": output})
    raise LLMError("the model kept calling tools instead of answering")


MAX_EXTRA_TURNS = 3  # turns allowed beyond the tool budget before giving up on a model that never answers


def _json_format(name: str, schema: dict[str, Any]) -> dict[str, Any]:
    return {"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}}


# Network hiccups (a dropped connection, a timeout, a busy or failing server) are retried a few times with a
# short wait: the first full Test A stopped on one. Never retried: a rejected key or a bad request.
NETWORK_RETRIES = 2
RETRY_WAIT_SECONDS = 3  # multiplied by the attempt number
_TEMPORARY_ERRORS = (openai.APIConnectionError, openai.RateLimitError, openai.InternalServerError)


def _create(client: Any, **request: Any) -> Any:
    for attempt in range(1 + NETWORK_RETRIES):
        try:
            # store=False: reviews are customer data, so ask OpenAI not to keep them.
            response = client.responses.create(**request, store=False)
            break
        except openai.AuthenticationError:
            # OpenAI's own message shows part of the key, so it is replaced, not passed on.
            raise LLMError("the API key was rejected: check OPENAI_API_KEY in the .env file") from None
        except _TEMPORARY_ERRORS as error:
            if attempt == NETWORK_RETRIES:
                raise LLMError(f"model call failed ({type(error).__name__})") from None
            time.sleep(RETRY_WAIT_SECONDS * (attempt + 1))
        except openai.OpenAIError as error:
            raise LLMError(f"model call failed ({type(error).__name__})") from None
    usage = USAGE[request["model"]]
    usage["calls"] += 1
    reported = getattr(response, "usage", None)
    if reported is not None:
        usage["input_tokens"] += getattr(reported, "input_tokens", 0) or 0
        usage["output_tokens"] += getattr(reported, "output_tokens", 0) or 0
    return response


def _as_input(item: Any) -> Any:
    """An output item in the form the next request takes as input."""
    return item.model_dump(exclude_none=True) if hasattr(item, "model_dump") else item


def _answer(output: list[Any]) -> dict[str, Any]:
    """The final answer in a response's output: its text parts joined and read as a JSON object."""
    parts = []
    for item in output:
        if getattr(item, "type", None) != "message":
            continue
        for content in item.content:
            if content.type == "refusal":
                raise LLMError(f"the model refused: {content.refusal}")
            if content.type == "output_text":
                parts.append(content.text)
    text = "".join(parts)
    if not text:
        raise LLMError("the model returned no answer")
    try:
        answer = json.loads(text)
    except json.JSONDecodeError:
        raise LLMError("the model's answer is not valid JSON") from None
    if not isinstance(answer, dict):
        raise LLMError("the model's answer is not a JSON object")
    return answer
