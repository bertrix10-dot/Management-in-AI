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


def test_main_list_is_at_most_the_top_six():
    # A ledger is read fast: only the top themes are cards (a 3x2 matrix), the rest go under "More topics".
    many = [stats_with(10 - i, 0.5) for i in range(MAIN_MAX_CARDS + 2)]

    assert MAIN_MAX_CARDS == 6
    assert main_flags(many) == [True] * 6 + [False, False]


def test_a_theme_too_small_for_a_card_does_not_use_up_a_card():
    # Cards go to the first six big-enough themes in ranking order, so the matrix is full whenever it can be.
    ranked = [stats_with(10, 0.5), stats_with(2, 0.5)] + [stats_with(9, 0.5)] * 6

    assert main_flags(ranked) == [True, False] + [True] * 5 + [False]


def test_main_list_still_needs_the_threshold():
    assert main_flags([stats_with(10, 0.5), stats_with(2, 0.5)]) == [True, False]


# --- rating impact: how much lower a topic's reviews are rated (severity), mixed with how common it is -------


def reviews_with(ratings):
    """{"R001": rating, ...} from a list of ratings, in order."""
    return make_reviews({f"R{i:03}": rating for i, rating in enumerate(ratings, 1)})


def ids(first, last):
    return [f"R{i:03}" for i in range(first, last + 1)]


def test_severity_is_the_gap_and_the_ranking_score_mixes_it_with_reach():
    # 10 reviews: 4 mention the problem and give 3 stars, the other 6 give 5 stars.
    reviews = reviews_with([3] * 4 + [5] * 6)
    stats = theme_stats(theme("Sizing", *[obs(i) for i in ids(1, 4)]), reviews)

    assert stats.others_average == pytest.approx(5.0)
    assert stats.gap == pytest.approx(2.0)  # shown on the bubble: "Impact on rating: -2.0"
    # Ranking score: the gap, pulled towards 0 for small topics (4 / (4 + 3)), times the square root of the share.
    assert stats.impact == pytest.approx(2 * 4 / 7 * 0.4 ** 0.5)


def test_a_very_low_rated_topic_outranks_a_common_mild_one():
    # 100 reviews: "Falls apart" in 11 rated 1, "Bit stiff" in 60 rated 3, the other 29 rated 5.
    reviews = reviews_with([1] * 11 + [3] * 60 + [5] * 29)
    falls_apart = theme("Falls apart", *[obs(i) for i in ids(1, 11)])
    stiff = theme("Bit stiff", *[obs(i) for i in ids(12, 71)])

    assert [s.theme.name for s in rank_themes([stiff, falls_apart], reviews).problems] == ["Falls apart", "Bit stiff"]


def test_a_severe_problem_outranks_a_more_frequent_mild_one():
    # 100 reviews: "runs tight" in 20 rated 4, "zip breaks" in 12 rated 1, the other 68 rated 5.
    reviews = reviews_with([4] * 20 + [1] * 12 + [5] * 68)
    tight = theme("Runs tight", *[obs(i) for i in ids(1, 20)])
    zip_breaks = theme("Zip breaks", *[obs(i) for i in ids(21, 32)])

    ranking = rank_themes([tight, zip_breaks], reviews)

    assert [s.theme.name for s in ranking.problems] == ["Zip breaks", "Runs tight"]


def test_a_tiny_angry_group_does_not_outrank_a_big_problem():
    # 200 reviews: 3 rated 1 mention "A", 60 rated 4 mention "B", the other 137 rated 5.
    reviews = reviews_with([1] * 3 + [4] * 60 + [5] * 137)
    a = theme("A", *[obs(i) for i in ids(1, 3)])
    b = theme("B", *[obs(i) for i in ids(4, 63)])

    assert [s.theme.name for s in rank_themes([a, b], reviews).problems] == ["B", "A"]


def test_one_extreme_review_does_not_outrank_a_real_problem():
    # The worry: 1 review at 1 star; "Tight" in 10 reviews at 4 stars; 60 others at 5 stars.
    reviews = reviews_with([1] + [4] * 10 + [5] * 60)
    broken = theme("Broken", obs("R001"))
    tight = theme("Tight", *[obs(i) for i in ids(2, 11)])

    ranking = rank_themes([broken, tight], reviews)

    assert [s.theme.name for s in ranking.problems] == ["Tight", "Broken"]
    assert ranking.problems[1].gap > ranking.problems[0].gap, "the single review is more severe, but far less common"


def test_problem_mentioned_in_happy_reviews_has_no_positive_impact_and_sinks():
    reviews = reviews_with([5] * 5 + [2] * 5)
    tolerated = theme("Tight but fine", *[obs(i) for i in ids(1, 5)])  # mentioned only in 5-star reviews
    real = theme("Late", *[obs(i) for i in ids(6, 8)])

    ranking = rank_themes([tolerated, real], reviews)

    assert ranking.problems[-1].theme.name == "Tight but fine"
    assert ranking.problems[-1].impact < 0


def test_strength_impact_is_positive_when_its_reviews_are_rated_higher():
    reviews = reviews_with([5] * 4 + [2] * 6)
    stats = theme_stats(theme("Warm", *[obs(i, "strength") for i in ids(1, 4)], kind="strength"), reviews)

    assert stats.gap == pytest.approx(3.0)
    assert stats.impact == pytest.approx(3 * 4 / 7 * 0.4 ** 0.5)


def test_equal_impact_goes_to_more_reviews():
    # Two reviews, both rated 1: no gap anywhere, so the theme in more reviews comes first.
    reviews = reviews_with([1, 1])
    ranking = rank_themes([theme("One", obs("R001")), theme("Both", obs("R001"), obs("R002"))], reviews)

    assert [s.theme.name for s in ranking.problems] == ["Both", "One"]
