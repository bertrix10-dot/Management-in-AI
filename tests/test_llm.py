# Tests for llm.py, with a fake client: these tests never call the real model and never need the API key.
from types import SimpleNamespace

import httpx
import openai
import pytest

from backend import llm
from backend.llm import LLMError, ask_json, list_models, run_agent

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


# --- run_agent: the model calls tools until it gives its final answer ------------------------------


def tool_call(name, arguments, call_id):
    return SimpleNamespace(type="function_call", name=name, arguments=arguments, call_id=call_id)


class FakeAgentModel:
    """One prepared list of output items per turn; records a copy of every request."""

    def __init__(self, *turns):
        self.responses = self
        self.calls = []
        self._turns = list(turns)

    def create(self, **kwargs):
        self.calls.append({**kwargs, "input": list(kwargs["input"])})
        return SimpleNamespace(output=self._turns.pop(0))


TOOLS = [{"name": "lookup", "description": "Looks something up.", "parameters": SCHEMA}]


def test_agent_answers_straight_away():
    model = FakeAgentModel([message(text('{"kind": "problem"}'))])
    conversation = [{"role": "user", "content": "Report."}]

    answer, used = run_agent("Write.", conversation, TOOLS, SCHEMA, lambda name, args: "x", tool_budget=5, model="m", client=model)

    assert (answer, used) == ({"kind": "problem"}, 0)
    [call] = model.calls
    assert call["tools"] == [{"type": "function", "strict": True, **TOOLS[0]}]
    assert call["tool_choice"] == "auto"
    assert call["store"] is False
    assert call["include"] == ["reasoning.encrypted_content"], "needed to continue a conversation that is not stored"
    assert call["text"]["format"]["strict"] is True


def test_agent_tool_call_is_handled_and_its_result_sent_back():
    model = FakeAgentModel([tool_call("lookup", '{"kind": "late"}', "c1")], [message(text('{"kind": "problem"}'))])
    seen = []

    def handle(name, args):
        seen.append((name, args))
        return '{"result_id": "t1"}'

    answer, used = run_agent("Write.", [{"role": "user", "content": "Report."}], TOOLS, SCHEMA, handle, tool_budget=5, model="m", client=model)

    assert answer == {"kind": "problem"} and used == 1
    assert seen == [("lookup", {"kind": "late"})]
    assert {"type": "function_call_output", "call_id": "c1", "output": '{"result_id": "t1"}'} in model.calls[1]["input"]


def test_agent_must_answer_once_the_budget_is_used():
    model = FakeAgentModel(
        [tool_call("lookup", '{"kind": "a"}', "c1"), tool_call("lookup", '{"kind": "b"}', "c2")],
        [message(text('{"kind": "problem"}'))],
    )
    handled = []

    answer, used = run_agent(
        "Write.", [], TOOLS, SCHEMA, lambda name, args: handled.append(args) or "ok", tool_budget=1, model="m", client=model
    )

    assert used == 1 and handled == [{"kind": "a"}]
    second_turn = model.calls[1]
    assert second_turn["tool_choice"] == "none"
    assert any(item.get("call_id") == "c2" and "budget" in item["output"] for item in second_turn["input"] if isinstance(item, dict))


def test_agent_tool_call_with_broken_arguments_gets_an_error_back():
    model = FakeAgentModel([tool_call("lookup", "{not json", "c1")], [message(text('{"kind": "problem"}'))])
    handled = []

    run_agent("Write.", [], TOOLS, SCHEMA, lambda name, args: handled.append(args) or "ok", tool_budget=5, model="m", client=model)

    assert handled == []
    assert any(item.get("call_id") == "c1" and "not valid JSON" in item["output"] for item in model.calls[1]["input"] if isinstance(item, dict))


def test_agent_that_keeps_calling_tools_is_stopped():
    model = FakeAgentModel(*[[tool_call("lookup", "{}", f"c{i}")] for i in range(10)])

    with pytest.raises(LLMError, match="kept calling tools"):
        run_agent("Write.", [], TOOLS, SCHEMA, lambda name, args: "ok", tool_budget=1, model="m", client=model)


# --- usage: calls and tokens per model, for cost estimates ----------------------------------------


def test_usage_is_counted_per_model():
    llm.reset_usage()
    client = FakeClient(output=[message(text('{"kind": "problem"}'))])
    client.create = lambda **kwargs: SimpleNamespace(
        output=[message(text('{"kind": "problem"}'))], usage=SimpleNamespace(input_tokens=120, output_tokens=30)
    )

    ask_json("i", "p", SCHEMA, model="small-one", client=client)
    ask_json("i", "p", SCHEMA, model="small-one", client=client)

    assert llm.USAGE["small-one"] == {"calls": 2, "input_tokens": 240, "output_tokens": 60}
    llm.reset_usage()
    assert llm.USAGE == {}


# --- retries for network hiccups (the first full Test A stopped on one) --------------------------------------



class FlakyClient:
    """Fails with the given errors first, then answers."""

    def __init__(self, *errors):
        self.responses = self
        self.calls = 0
        self._errors = list(errors)

    def create(self, **kwargs):
        self.calls += 1
        if self._errors:
            raise self._errors.pop(0)
        return SimpleNamespace(output=[message(text('{"kind": "problem"}'))])


def connection_error():
    return openai.APIConnectionError(request=httpx.Request("POST", "https://api.openai.com/v1/responses"))


def test_a_dropped_connection_is_retried(monkeypatch):
    monkeypatch.setattr(llm, "RETRY_WAIT_SECONDS", 0)
    client = FlakyClient(connection_error(), connection_error())

    assert ask_json("i", "p", SCHEMA, model="m", client=client) == {"kind": "problem"}
    assert client.calls == 3


def test_retries_stop_after_the_limit(monkeypatch):
    monkeypatch.setattr(llm, "RETRY_WAIT_SECONDS", 0)
    client = FlakyClient(*[connection_error() for _ in range(llm.NETWORK_RETRIES + 1)])

    with pytest.raises(LLMError, match="APIConnectionError"):
        ask_json("i", "p", SCHEMA, model="m", client=client)
    assert client.calls == 1 + llm.NETWORK_RETRIES


def test_other_errors_are_not_retried(monkeypatch):
    monkeypatch.setattr(llm, "RETRY_WAIT_SECONDS", 0)
    client = FlakyClient(openai.OpenAIError("something else"))

    with pytest.raises(LLMError):
        ask_json("i", "p", SCHEMA, model="m", client=client)
    assert client.calls == 1
