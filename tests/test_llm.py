# Tests for llm.py, with a fake client: these tests never call the real model and never need the API key.
from types import SimpleNamespace

import openai
import pytest

from backend import llm
from backend.llm import LLMError, ask_json, list_models

SCHEMA = {"type": "object", "properties": {"kind": {"type": "string"}}, "required": ["kind"], "additionalProperties": False}


def message(*contents):
    return SimpleNamespace(type="message", content=list(contents))


def text(value):
    return SimpleNamespace(type="output_text", text=value)


class FakeClient:
    """Stands in for openai.OpenAI(): records each call and returns a prepared answer (or raises)."""

    def __init__(self, output=None, error=None):
        self.calls = []
        self.responses = self
        self._output, self._error = output, error

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self._error:
            raise self._error
        return SimpleNamespace(output=self._output)


def test_returns_the_answer_as_a_dict_and_asks_for_strict_json():
    client = FakeClient(output=[message(text('{"kind": "problem"}'))])

    answer = ask_json("Classify.", "Arrived late.", SCHEMA, name="classification", model="some-model", client=client)

    assert answer == {"kind": "problem"}
    [call] = client.calls
    assert call["model"] == "some-model"
    assert call["instructions"] == "Classify."
    assert call["input"] == "Arrived late."
    assert call["text"] == {"format": {"type": "json_schema", "name": "classification", "schema": SCHEMA, "strict": True}}
    assert call["store"] is False, "reviews are customer data: ask OpenAI not to keep them"


def test_answer_split_over_several_text_parts_is_joined():
    client = FakeClient(output=[SimpleNamespace(type="reasoning"), message(text('{"kind": '), text('"strength"}'))])

    assert ask_json("i", "p", SCHEMA, model="m", client=client) == {"kind": "strength"}


@pytest.mark.parametrize(
    "output, problem",
    [
        ([message(SimpleNamespace(type="refusal", refusal="I can't help with that."))], "refused: I can't help"),
        ([message(text("not json"))], "not valid JSON"),
        ([message(text("[1, 2]"))], "not a JSON object"),
        ([], "no answer"),
    ],
)
def test_unusable_answers_raise_a_clear_error(output, problem):
    with pytest.raises(LLMError, match=problem):
        ask_json("i", "p", SCHEMA, model="m", client=FakeClient(output=output))


def test_failed_call_is_reported_without_its_details():
    client = FakeClient(error=openai.OpenAIError("details that could include part of a key"))

    with pytest.raises(LLMError) as error:
        ask_json("i", "p", SCHEMA, model="m", client=client)

    assert "model call failed" in str(error.value)
    assert "details" not in str(error.value)


def test_small_model_is_the_default(monkeypatch):
    monkeypatch.setattr(llm, "SMALL_MODEL", "small-one")
    client = FakeClient(output=[message(text('{"kind": "problem"}'))])

    ask_json("i", "p", SCHEMA, client=client)

    assert client.calls[0]["model"] == "small-one"


def test_no_model_chosen_yet(monkeypatch):
    monkeypatch.setattr(llm, "SMALL_MODEL", None)

    with pytest.raises(LLMError, match="no model chosen"):
        ask_json("i", "p", SCHEMA, client=FakeClient(output=[]))


def test_missing_api_key_is_explained(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with pytest.raises(LLMError, match="OPENAI_API_KEY"):
        ask_json("i", "p", SCHEMA, model="m")


# --- list_models: free call that shows which models the account can use (and that the key works) ---------


class FakeModels:
    def __init__(self, ids=(), error=None):
        self.models = self
        self._ids, self._error = ids, error

    def list(self):
        if self._error:
            raise self._error
        return [SimpleNamespace(id=model_id) for model_id in self._ids]


def test_list_models_returns_sorted_names():
    assert list_models(client=FakeModels(ids=["model-b", "model-a"])) == ["model-a", "model-b"]


def test_list_models_failure_is_reported_without_its_details():
    with pytest.raises(LLMError) as error:
        list_models(client=FakeModels(error=openai.OpenAIError("details that could include part of a key")))

    assert "details" not in str(error.value)


def test_list_models_missing_api_key_is_explained(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with pytest.raises(LLMError, match="OPENAI_API_KEY"):
        list_models()
