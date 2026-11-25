# The ONLY file that calls the AI model: sends prompts, returns structured answers.
# Every other module goes through ask_json(). Tests pass a fake client, so they never call the real model.
import json
import os
from typing import Any

import openai

# Which models to use (NOTES.md). Dated names on purpose: a plain name like "gpt-5.4-mini" can be moved by
# OpenAI to a newer version, which would change results between eval runs. Upgrade by editing these lines.
SMALL_MODEL: str | None = "gpt-5.4-mini-2026-03-17"  # extraction, voting, grouping: many calls, cheap and fast
LARGE_MODEL: str | None = "gpt-5.5-2026-04-23"  # report agent: one run per report, so it can be stronger


class LLMError(Exception):
    """The model could not give a usable answer. Messages never include the API key."""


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

    try:
        response = client.responses.create(
            model=model,
            instructions=instructions,
            input=prompt,
            text={"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}},
            store=False,  # reviews are customer data: ask OpenAI not to keep the response
        )
    except openai.AuthenticationError:
        # OpenAI's own message shows part of the key, so it is replaced, not passed on.
        raise LLMError("the API key was rejected: check OPENAI_API_KEY in the .env file") from None
    except openai.OpenAIError as error:
        raise LLMError(f"model call failed ({type(error).__name__})") from None

    parts = []
    for item in response.output:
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
