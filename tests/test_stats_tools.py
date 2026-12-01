# Tests for the analysis tools in stats.py that the report agent calls.
# Every tool returns a small Table, capped, that says how many rows there were before the cap.
from datetime import date

import pytest

from backend import stats
from backend.extract import Observation
from backend.loader import Review
from backend.stats import (
    MAX_QUOTES,
    MAX_ROWS,
    anomalies,
    buyer_history,
    co_occurrence,
    compare_periods,
    contrast_products,
    crosstab,
    emerging_themes,
    keyword_search,
    quotes_for_reviews,
    rating_mismatch,
    silent_reviews,
    pattern_stats,
    check_pattern,
)
from backend.themes import Theme


def review(review_id, product, buyer_key, day, rating, comment):
    return Review(id=review_id, product=product, buyer_key=buyer_key, date=date.fromisoformat(day), rating=rating, comment=comment)


REVIEWS = {
    r.id: r
    for r in [
        review("R1", "Jacket", "B1", "2026-03-02", 1, "Arrived late and the box was crushed."),
        review("R2", "Jacket", "B2", "2026-03-10", 2, "Late again, the courier lost it."),
        review("R3", "Boots", "B1", "2026-04-05", 5, "Great boots, fast delivery."),
        review("R4", "Boots", "", "2026-04-20", 4, "Comfortable."),
        review("R5", "Jacket", "B3", "2026-04-22", 2, "Box crushed, item fine."),
    ]
}


def obs(review_id, quote, kind="problem", status="verified"):
    return Observation(review_id=review_id, kind=kind, topic="t", quote=quote, status=status)


THEMES = [
    Theme("Late delivery", "problem", (obs("R1", "Arrived late"), obs("R2", "Late again"))),
    Theme("Damaged box", "problem", (obs("R1", "the box was crushed"), obs("R5", "Box crushed"), obs("R2", "lost it", status="flagged"))),
    Theme(
        "Comfort",
        "strength",
        (obs("R3", "Great boots", "strength"), obs("R4", "Comfortable", "strength", status="resolved_by_vote")),
    ),
]


# --- crosstab ---------------------------------------------------------------------------------


def test_crosstab_theme_by_product_counts_different_reviews():
    table = crosstab("theme", "product", THEMES, REVIEWS)

    assert table.columns == ("theme", "product", "reviews")
    assert table.rows == (("Comfort", "Boots", 2), ("Damaged box", "Jacket", 2), ("Late delivery", "Jacket", 2))
    assert table.total_rows == 3


def test_crosstab_product_by_month():
    table = crosstab("product", "month", THEMES, REVIEWS)

    assert table.rows == (("Boots", "2026-04", 2), ("Jacket", "2026-03", 2), ("Jacket", "2026-04", 1))


def test_crosstab_buyer_type_returning_one_time_unknown():
    # B1 wrote two reviews (returning), B2 and B3 one each (one-time), R4 has no buyer (unknown).
    table = crosstab("buyer_type", "rating", THEMES, REVIEWS)

    assert table.rows == (("one-time", "2", 2), ("returning", "1", 1), ("returning", "5", 1), ("unknown", "4", 1))


def test_crosstab_with_filter():
    table = crosstab("theme", "month", THEMES, REVIEWS, where={"product": "Jacket"})

    assert table.rows == (("Late delivery", "2026-03", 2), ("Damaged box", "2026-03", 1), ("Damaged box", "2026-04", 1))


def test_crosstab_output_is_capped_but_reports_the_total():
    many = [Theme(f"Theme {i:02}", "problem", (obs("R1", "late"),)) for i in range(MAX_ROWS + 5)]

    table = crosstab("theme", "product", many, REVIEWS)

    assert len(table.rows) == MAX_ROWS
    assert table.total_rows == MAX_ROWS + 5


@pytest.mark.parametrize("a, b", [("theme", "colour"), ("product", "product")])
def test_crosstab_rejects_unknown_or_repeated_dimensions(a, b):
    with pytest.raises(ValueError):
        crosstab(a, b, THEMES, REVIEWS)


# --- co-occurrence ----------------------------------------------------------------------------


def test_co_occurrence_finds_themes_in_the_same_reviews():
    # Late delivery: R1, R2. Damaged box counts R1 and R5 (R2 is flagged): 1 shared review = half of Late delivery.
    table = co_occurrence("Late delivery", THEMES)

    assert table.columns == ("theme", "shared_reviews", "share")
    assert table.rows == (("Damaged box", 1, 0.5),)


def test_co_occurrence_unknown_theme():
    with pytest.raises(ValueError, match="Missing theme"):
        co_occurrence("Missing theme", THEMES)


# --- keyword search ---------------------------------------------------------------------------


def test_keyword_search_whole_words_any_case():
    table = keyword_search("late", REVIEWS)

    assert [row[0] for row in table.rows] == ["R1", "R2"]
    assert all("late" in snippet.lower() for _, snippet in table.rows)


def test_keyword_search_snippets_are_short():
    long_review = review("R9", "Jacket", "B9", "2026-05-01", 3, "word " * 100 + "courier" + " word" * 100)

    [(review_id, snippet)] = keyword_search("courier", {"R9": long_review}).rows

    assert "courier" in snippet
    assert len(snippet) < 200


def test_keyword_search_is_capped_but_reports_the_total():
    reviews = {f"R{i:02}": review(f"R{i:02}", "Jacket", "", "2026-05-01", 3, "late") for i in range(MAX_ROWS + 3)}

    table = keyword_search("late", reviews)

    assert len(table.rows) == MAX_ROWS
    assert table.total_rows == MAX_ROWS + 3


def test_keyword_search_rejects_empty_keyword():
    with pytest.raises(ValueError):
        keyword_search("  ", REVIEWS)


# --- quotes by review id ----------------------------------------------------------------------


def test_quotes_for_reviews_only_counted_quotes():
    table = quotes_for_reviews(["R2", "R1"], THEMES)

    assert table.columns == ("review_id", "theme", "quote")
    assert table.rows == (
        ("R2", "Late delivery", "Late again"),  # R2's "lost it" is flagged, so not shown
        ("R1", "Late delivery", "Arrived late"),
        ("R1", "Damaged box", "the box was crushed"),
    )


def test_quotes_for_reviews_is_capped():
    themes = [Theme(f"T{i}", "problem", (obs("R1", f"quote {i}"),)) for i in range(MAX_QUOTES + 2)]

    table = quotes_for_reviews(["R1"], themes)

    assert len(table.rows) == MAX_QUOTES
    assert table.total_rows == MAX_QUOTES + 2


# --- compare periods --------------------------------------------------------------------------


def test_compare_periods_shares_are_out_of_each_periods_reviews():
    # March: R1, R2 (2 reviews). April: R3, R4, R5 (3 reviews).
    table = compare_periods(
        (date(2026, 3, 1), date(2026, 3, 31)), (date(2026, 4, 1), date(2026, 4, 30)), THEMES, REVIEWS
    )

    assert table.columns == ("theme", "kind", "reviews_a", "share_a", "reviews_b", "share_b", "change")
    assert [row[0] for row in table.rows] == ["Late delivery", "Comfort", "Damaged box"], "biggest change first"
    late, comfort, damaged = table.rows
    assert late == ("Late delivery", "problem", 2, 1.0, 0, 0.0, -1.0)
    assert comfort[2:] == (0, 0.0, 2, pytest.approx(2 / 3), pytest.approx(2 / 3))
    assert damaged[2:] == (1, 0.5, 1, pytest.approx(1 / 3), pytest.approx(-1 / 6))


def test_compare_periods_rejects_an_empty_or_backwards_period():
    with pytest.raises(ValueError, match="no reviews"):
        compare_periods((date(2025, 1, 1), date(2025, 1, 31)), (date(2026, 4, 1), date(2026, 4, 30)), THEMES, REVIEWS)
    with pytest.raises(ValueError, match="start"):
        compare_periods((date(2026, 3, 31), date(2026, 3, 1)), (date(2026, 4, 1), date(2026, 4, 30)), THEMES, REVIEWS)


# --- contrast products ------------------------------------------------------------------------


def test_contrast_products_counts_a_problem_and_a_strength_per_product():
    table = contrast_products("Damaged box", "Comfort", THEMES, REVIEWS)

    assert table.columns == ("product", "problem_reviews", "strength_reviews")
    assert table.rows == (("Boots", 0, 2), ("Jacket", 2, 0))


def test_contrast_products_needs_a_problem_then_a_strength():
    with pytest.raises(ValueError, match="problem"):
        contrast_products("Comfort", "Damaged box", THEMES, REVIEWS)


# --- silent reviews ---------------------------------------------------------------------------


def test_silent_reviews_are_those_nothing_was_extracted_from():
    reviews = dict(REVIEWS)
    reviews["R6"] = review("R6", "Boots", "B6", "2026-04-21", 4, "")  # rating only
    reviews["R7"] = review("R7", "Jacket", "B7", "2026-04-23", 3, "Okay I guess.")  # nothing extracted

    table = silent_reviews(THEMES, reviews)

    assert table.columns == ("product", "rating", "silent_reviews", "reviews", "share")
    # Boots 4 stars: R4 (extracted) and R6 (silent). Jacket 3 stars: only R7 (silent).
    assert table.rows == (("Boots", "4", 1, 2, 0.5), ("Jacket", "3", 1, 1, 1.0))


# --- buyer history ----------------------------------------------------------------------------


def test_buyer_history_lists_returning_buyers_reviews_in_date_order():
    table = buyer_history(THEMES, REVIEWS)

    assert table.columns == ("buyer", "date", "review_id", "rating", "themes")
    assert table.rows == (
        ("B1", "2026-03-02", "R1", 1, "Damaged box; Late delivery"),
        ("B1", "2026-04-05", "R3", 5, "Comfort"),
    )


# --- rating-text mismatch ---------------------------------------------------------------------


def test_rating_mismatch_problems_in_high_ratings_and_strengths_in_low_ratings():
    themes = THEMES + [
        Theme("Slow app", "problem", (obs("R3", "x"), obs("R1", "x"))),  # R3 is 5 stars: mismatch
        Theme("Nice colour", "strength", (obs("R2", "x", "strength"),)),  # R2 is 2 stars: mismatch
    ]

    table = rating_mismatch(themes, REVIEWS)

    assert table.columns == ("theme", "kind", "mismatched_reviews", "theme_reviews", "share")
    assert table.rows == (("Nice colour", "strength", 1, 1, 1.0), ("Slow app", "problem", 1, 2, 0.5))


# --- emerging themes --------------------------------------------------------------------------

EMERGING_REVIEWS = {
    r.id: r
    for r in [
        review("X0", "App", "", "2026-05-01", 3, "x"),
        review("P1", "App", "", "2026-05-15", 2, "x"),
        review("P2", "App", "", "2026-05-16", 2, "x"),
        review("P3", "App", "", "2026-05-17", 2, "x"),
        review("N1", "App", "", "2026-05-25", 1, "x"),
        review("N2", "App", "", "2026-05-26", 1, "x"),
        review("N3", "App", "", "2026-05-27", 1, "x"),
        review("N4", "App", "", "2026-05-28", 1, "x"),
        review("N5", "App", "", "2026-05-29", 1, "x"),
        review("N6", "App", "", "2026-05-31", 1, "x"),
    ]
}
EMERGING_THEMES = [
    Theme("App crashes", "problem", tuple(obs(i, "x") for i in ("P1", "N1", "N2", "N3", "N4"))),  # 1 -> 4
    Theme("Late", "problem", tuple(obs(i, "x") for i in ("P2", "P3", "N4", "N5", "N6"))),  # 2 -> 3: not doubled
    Theme("New thing", "problem", tuple(obs(i, "x") for i in ("N3", "N5", "N6"))),  # 0 -> 3: new
]


def test_emerging_themes_in_a_window_chosen_by_the_agent():
    # Newest review 05-31. Window 10 days: recent 05-22..05-31, previous 05-12..05-21.
    table = emerging_themes(EMERGING_THEMES, EMERGING_REVIEWS, window_days=10)

    assert table.columns == ("theme", "kind", "recent_reviews", "previous_reviews", "first_seen")
    assert table.rows == (("App crashes", "problem", 4, 1, "2026-05-15"), ("New thing", "problem", 3, 0, "2026-05-27"))


def test_emerging_themes_window_as_a_share_of_the_timeline():
    # The file spans 31 days (05-01..05-31). The last 33% = 10 whole days, the same window as above.
    table = emerging_themes(EMERGING_THEMES, EMERGING_REVIEWS, window_share=0.33)

    assert table.rows == (("App crashes", "problem", 4, 1, "2026-05-15"), ("New thing", "problem", 3, 0, "2026-05-27"))


def test_emerging_themes_half_the_timeline_still_fits():
    emerging_themes(EMERGING_THEMES, EMERGING_REVIEWS, window_share=0.5)


@pytest.mark.parametrize("share", [0, 0.6, 1])
def test_emerging_themes_rejects_a_share_where_two_windows_cannot_fit(share):
    with pytest.raises(ValueError, match="window_share"):
        emerging_themes(EMERGING_THEMES, EMERGING_REVIEWS, window_share=share)


@pytest.mark.parametrize("window", [{}, {"window_days": 10, "window_share": 0.3}])
def test_emerging_themes_needs_exactly_one_kind_of_window(window):
    with pytest.raises(ValueError, match="exactly one"):
        emerging_themes(EMERGING_THEMES, EMERGING_REVIEWS, **window)


def test_emerging_themes_refuses_a_window_with_no_history_before_it():
    # Window 20 days: the previous period would start 04-22, before the first review (05-01).
    with pytest.raises(ValueError, match="history"):
        emerging_themes(EMERGING_THEMES, EMERGING_REVIEWS, window_days=20)


def test_emerging_themes_rejects_a_zero_window():
    with pytest.raises(ValueError):
        emerging_themes(EMERGING_THEMES, EMERGING_REVIEWS, window_days=0)


# --- anomalies --------------------------------------------------------------------------------


def test_anomalies_spikes_and_buyer_bursts():
    reviews = {
        r.id: r
        for r in [
            review("A1", "Jacket", "B1", "2026-06-01", 3, "Fine product overall, nothing special here."),
            review("A2", "Jacket", "B7", "2026-06-10", 1, "Terrible service, never again from this shop."),
            review("A3", "Jacket", "B7", "2026-06-10", 1, "Terrible quality, the zip broke the first day."),
            review("A4", "Jacket", "B7", "2026-06-10", 5, "Great!"),
            review("A5", "Jacket", "B2", "2026-06-10", 5, "Great!"),
            review("A6", "Jacket", "B3", "2026-06-10", 1, "The jacket arrived torn and nobody answered my emails."),
            review("A7", "Jacket", "B4", "2026-06-10", 3, "Okay."),
            review("A8", "Jacket", "B5", "2026-06-20", 1, "The jacket arrived torn and nobody answered my emails!!"),
        ]
    }

    table = anomalies(reviews)

    assert table.columns == ("anomaly", "date", "reviews", "review_ids")
    assert table.rows == (
        # 6 reviews on 06-10; the average day (8 reviews over 20 days) has 0.4.
        ("spike", "2026-06-10", 6, "A2;A3;A4;A5;A6;A7"),
        # B7 posted 3 reviews on 06-10. (A6 and A8 are near-identical, but near-duplicates are not checked.)
        ("buyer_burst", "2026-06-10", 3, "A2;A3;A4"),
    )


def test_no_anomalies_in_normal_data():
    assert anomalies(REVIEWS).rows == ()


# --- patterns: is a theme more common in a group than in the other reviews? ----------------------------
# 20 reviews. R01-R08: Hoodie, May 2026, 1 star. R09-R20: Jacket, March 2026, 4 stars. B1 wrote R01 and R02.

PATTERN_REVIEWS = {
    f"R{i:02}": review(
        f"R{i:02}",
        "Hoodie" if i <= 8 else "Jacket",
        "B1" if i <= 2 else f"B{i}",
        f"2026-05-{i:02}" if i <= 8 else f"2026-03-{i:02}",
        1 if i <= 8 else 4,
        "x",
    )
    for i in range(1, 21)
}


def theme_of(name, numbers, kind="problem"):
    return Theme(name, kind, tuple(obs(f"R{n:02}", f"{name} quote {n}", kind) for n in numbers))


PATTERN_THEMES = [
    theme_of("Late delivery", range(1, 9)),  # R01-R08
    theme_of("Damaged box", [1, 2, 3, 4, 5, 6, 9]),  # 6 of the 8 late ones, 1 of the other 12
    theme_of("Price", [1, 2, 3, 10]),  # 3 of 8 vs 1 of 12: more common, but only 3 reviews
    theme_of("Comfort", [1, 2, 11, 12, 13], kind="strength"),  # 2 of 8 vs 3 of 12: 25% both: no pattern
]
LATE = {"kind": "theme", "value": "Late delivery", "start": None, "end": None}


def test_strong_pattern_numbers_are_computed_by_code():
    p = pattern_stats("Damaged box", LATE, PATTERN_THEMES, PATTERN_REVIEWS)

    assert (p.support, p.group_size, p.others_size) == (6, 8, 12)
    assert p.rate_in == pytest.approx(6 / 8) and p.rate_out == pytest.approx(1 / 12)
    assert p.lift == pytest.approx(9.0)
    # Chance of 6 or more of the 7 damaged-box reviews landing in a group of 8 out of 20 by luck:
    # (C(7,6)*C(13,2) + C(7,7)*C(13,1)) / C(20,8) = 559 / 125970.
    assert p.chance == pytest.approx(559 / 125970)
    assert p.grade == "strong"
    assert p.review_ids == ("R01", "R02", "R03", "R04", "R05", "R06")
    assert p.group_label == "reviews mentioning Late delivery"


def test_pattern_with_few_reviews_is_only_possible():
    assert pattern_stats("Price", LATE, PATTERN_THEMES, PATTERN_REVIEWS).grade == "possible"


def test_theme_no_more_common_in_the_group_is_not_a_pattern():
    p = pattern_stats("Comfort", LATE, PATTERN_THEMES, PATTERN_REVIEWS)

    assert p.lift == pytest.approx(1.0) and p.grade == "none"


@pytest.mark.parametrize(
    "group, size, label",
    [
        ({"kind": "product", "value": "Hoodie", "start": None, "end": None}, 8, "Hoodie reviews"),
        ({"kind": "period", "value": None, "start": "2026-05-01", "end": "2026-05-31"}, 8, "reviews from 2026-05-01 to 2026-05-31"),
        ({"kind": "rating", "value": "1", "start": None, "end": None}, 8, "1-star reviews"),
        ({"kind": "rating", "value": "4-5", "start": None, "end": None}, 12, "4–5 star reviews"),
        ({"kind": "rating", "value": "1-2", "start": None, "end": None}, 8, "1–2 star reviews"),
        ({"kind": "rating", "value": "4-4", "start": None, "end": None}, 12, "4-star reviews"),
        ({"kind": "buyer_type", "value": "returning", "start": None, "end": None}, 2, "reviews by returning buyers"),
    ],
)
def test_every_kind_of_group(group, size, label):
    p = pattern_stats("Damaged box", group, PATTERN_THEMES, PATTERN_REVIEWS)

    assert (p.group_size, p.group_label) == (size, label)


@pytest.mark.parametrize(
    "theme, group, problem",
    [
        ("Damaged box", {"kind": "product", "value": "Boots", "start": None, "end": None}, "unknown product"),
        ("Damaged box", {"kind": "rating", "value": "1-5", "start": None, "end": None}, "nothing to compare"),
        ("Late delivery", LATE, "itself"),
        ("Damaged box", {"kind": "colour", "value": "red", "start": None, "end": None}, "kind"),
        ("Missing", LATE, "unknown theme"),
    ],
)
def test_bad_patterns_are_explained(theme, group, problem):
    with pytest.raises(ValueError, match=problem):
        pattern_stats(theme, group, PATTERN_THEMES, PATTERN_REVIEWS)


def test_check_pattern_tool_lets_the_agent_check_an_idea():
    table = check_pattern("Damaged box", LATE, PATTERN_THEMES, PATTERN_REVIEWS)

    assert table.columns == ("theme", "group", "support", "share_in_group", "share_in_others", "lift", "chance", "grade")
    [row] = table.rows
    assert row[0:3] == ("Damaged box", "reviews mentioning Late delivery", 6) and row[-1] == "strong"


# --- star ratings: 5 down to 1, with zeros, for star-rating charts --------------------------------------------


def test_star_ratings_run_from_five_to_one_with_zeros():
    table = stats.fill_star_ratings(crosstab("rating", "product", THEMES, REVIEWS))

    assert table.columns == ("rating", "product", "reviews")
    assert table.rows == (
        ("5", "Jacket", 0), ("5", "Boots", 1),
        ("4", "Jacket", 0), ("4", "Boots", 1),
        ("3", "Jacket", 0), ("3", "Boots", 0),
        ("2", "Jacket", 2), ("2", "Boots", 0),
        ("1", "Jacket", 1), ("1", "Boots", 0),
    )
    assert table.total_rows == 10


def test_star_ratings_can_be_the_second_dimension():
    table = stats.fill_star_ratings(crosstab("product", "rating", THEMES, REVIEWS, where={"product": "Jacket"}))

    assert table.columns == ("product", "rating", "reviews")
    assert table.rows == (("Jacket", "5", 0), ("Jacket", "4", 0), ("Jacket", "3", 0), ("Jacket", "2", 2), ("Jacket", "1", 1))


def test_ratings_left_out_by_a_filter_are_not_shown_as_zero():
    where = {"rating": "2"}
    table = crosstab("rating", "product", THEMES, REVIEWS, where=where)

    assert stats.fill_star_ratings(table, where) == table
