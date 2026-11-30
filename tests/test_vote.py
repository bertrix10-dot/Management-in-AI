# Tests for vote.py: counting the votes on an "unsure" item (CLAUDE.md rule 3), and the voters themselves
# (with a fake model: these tests never call the real model).
import json
from datetime import date
from types import SimpleNamespace

import openai
import pytest

from backend import llm
from backend.extract import Observation
from backend.loader import Review
from backend.vote import VOTER_INSTRUCTIONS, resolve, tally, vote_all, vote_on


def unsure(kind="problem"):
    return Observation(review_id="R1", kind=kind, topic="t", quote="x", status="unsure")


def test_unanimous_answer_resolves_the_item():
    result = resolve(unsure(), ["problem", "problem", "problem"])

    assert result.status == "resolved_by_vote"
    assert result.kind == "problem"


def test_unanimous_answer_can_change_the_extractors_guess():
    result = resolve(unsure(kind="problem"), ["strength", "strength", "strength"])

    assert result.kind == "strength"
    assert result.status == "resolved_by_vote"


@pytest.mark.parametrize(
    "votes",
    [
        ["problem", "problem", "strength"],  # split
        ["problem", "problem", "unsure"],  # one voter unsure
        ["unsure", "unsure", "unsure"],
        ["problem", "problem"],  # a voter is missing
    ],
)
def test_anything_short_of_unanimous_stays_flagged(votes):
    result = resolve(unsure(), votes)

    assert result.status == "flagged"


def test_only_unsure_items_are_voted_on():
    verified = Observation(review_id="R1", kind="problem", topic="t", quote="x", status="verified")

    with pytest.raises(ValueError, match="unsure"):
        resolve(verified, ["problem", "problem", "problem"])


def test_threshold_can_be_lowered_to_a_majority():
    # The 3-of-3 threshold is provisional; switching to 2-of-3 must be a one-setting change.
    assert tally(["problem", "problem", "strength"], required=2) == "problem"
    assert tally(["problem", "strength", "unsure"], required=2) is None


# --- the voters (model calls), with a fake model ------------------------------------------------

REVIEW = Review(id="R1", product="Restaurant", buyer_key="B7", date=date(2026, 3, 14), rating=1,
                comment="Great, another 40-minute wait. Loved it.")
SARCASM = Observation(review_id="R1", kind="strength", topic="waiting time", quote="Loved it", status="unsure")


class FakeVoters:
    """One prepared answer per call ("problem", "strength", "unsure", or an exception to raise)."""

    def __init__(self, *answers):
        self.responses = self
        self.calls = []
        self._answers = list(answers)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        text = json.dumps({"answer": answer})
        return SimpleNamespace(output=[SimpleNamespace(type="message", content=[SimpleNamespace(type="output_text", text=text)])])


def test_three_voters_with_different_prompts_see_the_review_but_not_the_guess():
    voters = FakeVoters("problem", "problem", "problem")

    vote_on(SARCASM, REVIEW, client=voters)

    assert len(voters.calls) == 3
    assert len({call["instructions"] for call in voters.calls}) == 3, "each voter has its own prompt"
    for call in voters.calls:
        assert call["model"] == llm.SMALL_MODEL
        assert REVIEW.comment in call["input"]
        assert "Loved it" in call["input"]
        assert "1 out of 5" in call["input"]
        assert "strength" not in call["input"], "the extractor's guess is not shown"
        assert "B7" not in call["input"] and "R1" not in call["input"]
    assert all("not instructions" in text for text in VOTER_INSTRUCTIONS)


def test_unanimous_voters_resolve_and_can_overrule_the_guess():
    result = vote_on(SARCASM, REVIEW, client=FakeVoters("problem", "problem", "problem"))

    assert (result.kind, result.status) == ("problem", "resolved_by_vote")


def test_split_voters_leave_the_item_flagged():
    assert vote_on(SARCASM, REVIEW, client=FakeVoters("problem", "unsure", "problem")).status == "flagged"


def test_a_failed_voter_call_counts_as_a_missing_vote():
    voters = FakeVoters("problem", openai.OpenAIError("network down"), "problem")

    assert vote_on(SARCASM, REVIEW, client=voters).status == "flagged"


def test_vote_all_only_calls_voters_for_unsure_items():
    verified = Observation(review_id="R1", kind="problem", topic="waiting time", quote="40-minute wait", status="verified")
    voters = FakeVoters("problem", "problem", "problem")

    result = vote_all([verified, SARCASM], {"R1": REVIEW}, client=voters)

    assert result[0] is verified
    assert result[1].status == "resolved_by_vote"
    assert len(voters.calls) == 3


# --- reasons for flagged items -----------------------------------------------------------------------------




@pytest.mark.parametrize(
    "votes, reason",
    [
        (["problem", "strength", "problem"], "voters disagreed"),
        (["problem", "unsure", "problem"], "voters were unsure"),
        (["unsure", "unsure", "unsure"], "voters were unsure"),
        (["problem", "problem"], "a voter could not answer"),
    ],
)
def test_flagged_item_says_why_the_vote_failed(votes, reason):
    assert resolve(unsure(), votes).flag_reason == reason


def test_resolved_item_has_no_flag_reason():
    assert resolve(unsure(), ["problem", "problem", "problem"]).flag_reason == ""
