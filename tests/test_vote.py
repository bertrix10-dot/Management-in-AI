# Tests for vote.py: counting the votes on an "unsure" item (CLAUDE.md rule 3).
import pytest

from backend.extract import Observation
from backend.vote import resolve, tally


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
