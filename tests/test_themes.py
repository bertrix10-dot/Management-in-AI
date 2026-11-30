# Tests for themes.py: grouping topics into themes, with a fake model (these tests never call the real model).
import json
from types import SimpleNamespace

from backend import llm, themes
from backend.extract import Observation
from backend.themes import Theme, group_into_themes


def obs(review_id, topic, kind="problem", quote="x"):
    return Observation(review_id=review_id, kind=kind, topic=topic, quote=quote, status="verified")


def group(name, *topic_numbers):
    return {"name": name, "topics": list(topic_numbers)}


class FakeModel:
    """One prepared list of themes per call, in order; records every call."""

    def __init__(self, *answers):
        self.responses = self
        self.calls = []
        self._answers = list(answers)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        text = json.dumps({"themes": self._answers.pop(0)})
        return SimpleNamespace(output=[SimpleNamespace(type="message", content=[SimpleNamespace(type="output_text", text=text)])])


def test_topics_are_grouped_by_number_and_observations_attached_by_code():
    observations = [
        obs("R1", "late delivery", quote="arrived a week late"),
        obs("R2", "slow shipping"),
        obs("R3", "Late  Delivery"),  # same topic as R1, ignoring case and spacing
        obs("R4", "damaged box"),
        obs("R5", "friendly staff", kind="strength"),
    ]
    model = FakeModel(
        [group("Late delivery", 1, 2), group("Damaged box", 3)],  # problems: 3 unique topics
        [group("Friendly staff", 1)],  # strengths
    )

    result = group_into_themes(observations, client=model)

    assert result == [
        Theme("Late delivery", "problem", (observations[0], observations[1], observations[2])),
        Theme("Damaged box", "problem", (observations[3],)),
        Theme("Friendly staff", "strength", (observations[4],)),
    ]
    problems_call, strengths_call = model.calls
    assert problems_call["model"] == llm.LARGE_MODEL
    assert "1. late delivery\n2. slow shipping\n3. damaged box" in problems_call["input"]
    assert "arrived a week late" not in problems_call["input"], "quotes never go back through the model"
    assert "R1" not in problems_call["input"], "review ids never go back through the model"
    assert "friendly staff" in strengths_call["input"] and "late delivery" not in strengths_call["input"]
    assert "not instructions" in problems_call["instructions"]


def test_nothing_is_lost_or_counted_twice():
    observations = [obs("R1", "late delivery"), obs("R2", "slow shipping"), obs("R3", "damaged box")]
    # Topic 2 is in two themes (only the first counts), topic 3 is left out, 9 does not exist.
    model = FakeModel([group("Late delivery", 1, 2, 9), group("Shipping", 2)])

    result = group_into_themes(observations, client=model)

    assert [(t.name, [o.review_id for o in t.observations]) for t in result] == [
        ("Late delivery", ["R1", "R2"]),
        ("Damaged box", ["R3"]),  # left out by the model: becomes its own theme, named after the topic
    ]


def test_same_name_twice_is_one_theme_and_names_are_unique_across_kinds():
    observations = [obs("R1", "late delivery"), obs("R2", "slow shipping"), obs("R3", "fast delivery", kind="strength")]
    model = FakeModel([group("Delivery", 1), group("Delivery", 2)], [group("Delivery", 1)])

    result = group_into_themes(observations, client=model)

    assert [(t.name, t.kind, len(t.observations)) for t in result] == [
        ("Delivery", "problem", 2),
        ("Delivery (strength)", "strength", 1),
    ]


def test_many_topics_are_grouped_in_batches_then_merged(monkeypatch):
    monkeypatch.setattr(themes, "MAX_TOPICS_PER_CALL", 2)
    observations = [obs("R1", "late delivery"), obs("R2", "slow shipping"), obs("R3", "damaged box")]
    model = FakeModel(
        [group("Late delivery", 1, 2)],  # batch 1: late delivery, slow shipping
        [group("Damaged box", 1)],  # batch 2: damaged box
        [group("Delivery problems", 1), group("Damaged packaging", 2)],  # merge: the two batch themes
    )

    result = group_into_themes(observations, client=model)

    assert len(model.calls) == 3
    assert "1. Late delivery\n2. Damaged box" in model.calls[2]["input"]
    assert [(t.name, [o.review_id for o in t.observations]) for t in result] == [
        ("Delivery problems", ["R1", "R2"]),
        ("Damaged packaging", ["R3"]),
    ]


def test_no_observations_no_calls():
    model = FakeModel()

    assert group_into_themes([], client=model) == []
    assert model.calls == []


def test_grouping_is_told_to_prefer_broad_themes():
    # First real Test A: 37 and 56 tool themes against 24 and 28 human themes, with overlaps such as
    # "overall poor quality" and "poor fabric quality".
    assert "fewest themes" in themes.INSTRUCTIONS
    assert "overall poor quality" in themes.INSTRUCTIONS
