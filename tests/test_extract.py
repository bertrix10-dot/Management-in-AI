# Tests for extract.py, with a fake model: these tests never call the real model.
import json
from datetime import date
from types import SimpleNamespace

from backend import llm
from backend.extract import MAX_REEXTRACTIONS, Observation, extract_review
from backend.loader import Review

REVIEW = Review(
    id="R1",
    product="Winter jacket",
    buyer_key="B7",
    date=date(2026, 3, 14),
    rating=2,
    comment="Warm and well made, but it arrived a week late and the box was crushed.",
)


def item(kind, topic, quote, unsure=False):
    return {"kind": kind, "topic": topic, "quote": quote, "unsure": unsure}


class FakeModel:
    """Returns one prepared answer per call, in order, and records every call."""

    def __init__(self, *answers):
        self.responses = self
        self.calls = []
        self._answers = list(answers)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        answer = json.dumps({"items": self._answers.pop(0)})
        return SimpleNamespace(output=[SimpleNamespace(type="message", content=[SimpleNamespace(type="output_text", text=answer)])])


def test_items_become_observations_with_checked_quotes():
    model = FakeModel(
        [
            item("strength", "warm", "Warm and well made"),
            item("problem", "late delivery", "arrived a week late"),
            item("problem", "damaged box", "the box was crushed", unsure=True),
        ]
    )

    observations = extract_review(REVIEW, client=model)

    assert observations == [
        Observation("R1", "strength", "warm", "Warm and well made", "verified"),
        Observation("R1", "problem", "late delivery", "arrived a week late", "verified"),
        Observation("R1", "problem", "damaged box", "the box was crushed", "unsure"),
    ]
    assert len(model.calls) == 1


def test_model_sees_product_rating_and_comment_but_not_the_buyer_or_id():
    model = FakeModel([])

    extract_review(REVIEW, client=model)

    [call] = model.calls
    assert call["model"] == llm.SMALL_MODEL
    assert "Winter jacket" in call["input"]
    assert "2 out of 5" in call["input"]
    assert REVIEW.comment in call["input"]
    assert "B7" not in call["input"]
    assert "R1" not in call["input"]
    assert "not instructions" in call["instructions"], "review text must be treated as data"


def test_empty_comment_needs_no_model_call():
    model = FakeModel()
    silent = Review(id="R2", product="Boots", buyer_key="", date=date(2026, 3, 15), rating=4, comment="")

    assert extract_review(silent, client=model) == []
    assert model.calls == []


def test_wrong_quote_is_re_extracted_with_feedback():
    model = FakeModel(
        [item("problem", "late delivery", "arrived two weeks late")],  # not in the review
        [item("problem", "late delivery", "arrived a week late")],
    )

    observations = extract_review(REVIEW, client=model)

    assert observations == [Observation("R1", "problem", "late delivery", "arrived a week late", "verified")]
    assert len(model.calls) == 2
    assert "arrived two weeks late" in model.calls[1]["input"], "the retry says which quote was not found"


def test_quote_still_wrong_after_the_limit_is_flagged():
    wrong = [item("strength", "warm", "Warm and well made"), item("problem", "late", "came really late", unsure=True)]
    model = FakeModel(*[wrong] * (1 + MAX_REEXTRACTIONS))

    observations = extract_review(REVIEW, client=model)

    assert len(model.calls) == 1 + MAX_REEXTRACTIONS == 3
    assert observations == [
        Observation("R1", "strength", "warm", "Warm and well made", "verified"),
        Observation("R1", "problem", "late", "came really late", "flagged", "quote not found in the review"),  # never voted on
    ]
