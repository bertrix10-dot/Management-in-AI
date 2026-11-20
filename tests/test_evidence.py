# Tests for evidence.py: a quote must appear word for word in the review it cites,
# ignoring case, spacing and curly vs. straight quotes.
from datetime import date

import pytest

from backend.evidence import check_quote, quote_matches
from backend.loader import Review

COMMENT = "Arrived a week late and the box was crushed.\nStaff said it’s “normal”. Chocolate was fine."


@pytest.mark.parametrize(
    "quote",
    [
        "Arrived a week late",  # exact
        "ARRIVED A WEEK LATE",  # case
        "the box   was\tcrushed",  # extra spaces, tab
        "crushed. Staff said",  # line break in the review
        "it's \"normal\"",  # straight quotes, curly in the review
        "crushed.",  # punctuation at the edge
    ],
)
def test_quote_found_despite_case_spacing_and_quote_style(quote):
    assert quote_matches(quote, COMMENT)


def test_curly_quote_matches_straight_text():
    assert quote_matches("it’s “fine”", "Honestly it's \"fine\".")


@pytest.mark.parametrize(
    "quote",
    [
        "Arrived two weeks late",  # changed words
        "the box was damaged",  # paraphrase
        "Arrived ... the box",  # skipped words
        "box was crush",  # partial word at the end
        "ocolate was fine",  # partial word at the start
    ],
)
def test_quote_not_found(quote):
    assert not quote_matches(quote, COMMENT)


def test_whole_words_only():
    assert not quote_matches("late", "The chocolate was great.")
    assert quote_matches("late", "It came late, again.")


@pytest.mark.parametrize("quote", ["", "   ", "\n"])
def test_empty_quote_never_matches(quote):
    assert not quote_matches(quote, COMMENT)


def make_review(review_id, comment):
    return Review(id=review_id, product="Jacket", buyer_key="B1", date=date(2026, 3, 14), rating=2, comment=comment)


REVIEWS = {
    "R001": make_review("R001", "Arrived a week late."),
    "R002": make_review("R002", "Warm, and the sizing guide was spot on."),
}


def test_quote_checked_against_the_review_it_cites():
    assert check_quote("R001", "a week late", REVIEWS)
    assert not check_quote("R002", "a week late", REVIEWS), "quote from another review"


def test_unknown_review_id_fails():
    assert not check_quote("R999", "a week late", REVIEWS)
