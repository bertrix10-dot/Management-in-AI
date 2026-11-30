# Tests for stats.py: counting reviews behind each theme and ranking themes (CLAUDE.md "Ranking").
from datetime import date

import pytest

from backend.extract import Observation
from backend.loader import Review
from backend.stats import MAIN_MAX_CARDS, ThemeStats, is_main, main_flags, rank_themes, theme_stats, theme_summary
from backend.themes import Theme


def make_reviews(ratings):
    """ratings: {"R001": 2, ...} -> {"R001": Review(...), ...}"""
    return {
        review_id: Review(id=review_id, product="Jacket", buyer_key="B1", date=date(2026, 3, 1), rating=rating, comment="x")
        for review_id, rating in ratings.items()
    }


def obs(review_id, kind="problem", status="verified"):
    return Observation(review_id=review_id, kind=kind, topic="t", quote="x", status=status)


def theme(name, *observations, kind="problem"):
    return Theme(name=name, kind=kind, observations=tuple(observations))


REVIEWS = make_reviews({"R1": 1, "R2": 2, "R3": 4, "R4": 5, "R5": 3})


def test_counts_different_reviews_not_mentions():
    stats = theme_stats(theme("Late delivery", obs("R1"), obs("R1"), obs("R2")), REVIEWS)

    assert stats.review_count == 2
    assert stats.review_ids == ("R1", "R2")


def test_flagged_observations_do_not_count_but_resolved_by_vote_do():
    stats = theme_stats(
        theme("Late delivery", obs("R1"), obs("R2", status="flagged"), obs("R3", status="resolved_by_vote")),
        REVIEWS,
    )

    assert stats.review_ids == ("R1", "R3")


def test_average_rating_counts_each_review_once():
    # R1 (1 star) is mentioned twice, R3 (4 stars) once: average of 1 and 4, not of 1, 1 and 4.
    stats = theme_stats(theme("Late delivery", obs("R1"), obs("R1"), obs("R3")), REVIEWS)

    assert stats.average_rating == pytest.approx(2.5)


def test_share_is_out_of_all_reviews():
    stats = theme_stats(theme("Late delivery", obs("R1"), obs("R2")), REVIEWS)

    assert stats.share == pytest.approx(2 / 5)


def test_theme_with_only_flagged_observations_has_no_stats():
    assert theme_stats(theme("Late delivery", obs("R1", status="flagged")), REVIEWS) is None


def test_problems_and_strengths_are_ranked_separately_by_review_count():
    ranking = rank_themes(
        [
            theme("Friendly staff", obs("R3", "strength"), obs("R4", "strength"), kind="strength"),
            theme("Late delivery", obs("R1")),
            theme("Damaged box", obs("R1"), obs("R2"), obs("R5")),
            theme("Good price", obs("R4", "strength"), kind="strength"),
        ],
        REVIEWS,
    )

    assert [s.theme.name for s in ranking.problems] == ["Damaged box", "Late delivery"]
    assert [s.theme.name for s in ranking.strengths] == ["Friendly staff", "Good price"]


def test_tie_goes_to_lower_average_rating_then_name():
    ranking = rank_themes(
        [
            theme("C higher rating", obs("R3"), obs("R4")),  # 2 reviews, average 4.5
            theme("B lower rating", obs("R1"), obs("R2")),  # 2 reviews, average 1.5
            theme("A same as B", obs("R1"), obs("R2")),  # 2 reviews, average 1.5 -> name decides
        ],
        REVIEWS,
    )

    assert [s.theme.name for s in ranking.problems] == ["A same as B", "B lower rating", "C higher rating"]


def test_themes_with_only_flagged_observations_are_not_ranked():
    ranking = rank_themes([theme("Late delivery", obs("R1", status="flagged"))], REVIEWS)

    assert ranking.problems == []


# --- relevance threshold and theme summary ----------------------------------------------------


def stats_with(review_count, share):
    return ThemeStats(theme=theme("T"), review_ids=(), review_count=review_count, average_rating=3.0, share=share)


@pytest.mark.parametrize(
    "review_count, share, main",
    [
        (3, 0.015, True),  # 3 of 200 reviews
        (2, 0.01, False),  # fewer than 3 reviews
        (50, 0.01, True),  # 50 of 5,000 reviews: exactly 1%
        (49, 0.0098, False),  # 49 of 5,000 reviews: under 1%
    ],
)
def test_main_list_needs_three_reviews_and_one_percent(review_count, share, main):
    assert is_main(stats_with(review_count, share)) is main


def test_theme_summary_is_a_one_row_table():
    table = theme_summary("Late delivery", [theme("Late delivery", obs("R1"), obs("R2"))], REVIEWS)

    assert table.columns == ("theme", "kind", "review_count", "share", "average_rating")
    assert table.rows == (("Late delivery", "problem", 2, 0.4, 1.5),)


def test_theme_summary_refuses_unknown_or_all_flagged_themes():
    with pytest.raises(ValueError, match="unknown theme"):
        theme_summary("Missing", [], REVIEWS)
    with pytest.raises(ValueError, match="no counted"):
        theme_summary("Late", [theme("Late", obs("R1", status="flagged"))], REVIEWS)


def test_main_list_is_at_most_the_top_five():
    # A ledger is read fast: only the top themes are cards, the rest go under "More topics".
    many = [stats_with(10 - i, 0.5) for i in range(MAIN_MAX_CARDS + 2)]

    assert MAIN_MAX_CARDS == 5
    assert main_flags(many) == [True] * 5 + [False, False]


def test_main_list_still_needs_the_threshold():
    assert main_flags([stats_with(10, 0.5), stats_with(2, 0.5)]) == [True, False]
