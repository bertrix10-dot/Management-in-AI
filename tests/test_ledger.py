# Tests for ledger.py: checking the report agent's building blocks and building the page data.
from datetime import date

import pytest

from backend import ledger
from backend.extract import Observation
from backend.ledger import Context, build_ledger, check_blocks, render_block
from backend.loader import Review
from backend.themes import Theme


def review(review_id, product, buyer_key, day, rating):
    return Review(id=review_id, product=product, buyer_key=buyer_key, date=date.fromisoformat(day), rating=rating, comment="x")


def obs(review_id, quote, kind="problem", status="verified"):
    return Observation(review_id=review_id, kind=kind, topic="t", quote=quote, status=status)


REVIEWS = {
    r.id: r
    for r in [
        review("R1", "Jacket", "B1", "2026-03-02", 1),
        review("R2", "Jacket", "B2", "2026-03-10", 2),
        review("R3", "Boots", "B1", "2026-04-05", 5),
        review("R4", "Boots", "", "2026-04-20", 4),
        review("R5", "Jacket", "B3", "2026-04-22", 2),
    ]
}
THEMES = [
    Theme("Late delivery", "problem", (obs("R1", "Arrived late"), obs("R2", "Late again"))),
    Theme("Damaged box", "problem", (obs("R1", "box was crushed"), obs("R5", "Box crushed"), obs("R2", "lost it", status="flagged"))),
    Theme("Comfort", "strength", (obs("R3", "Great boots", "strength"), obs("R4", "Comfortable", "strength", "resolved_by_vote"))),
    Theme("Price", "problem", (obs("R1", "too expensive"), obs("R2", "pricey"), obs("R5", "overpriced"))),
]
NEVER_MATCHED = Observation(review_id="R4", kind="problem", topic="t", quote="made-up quote", status="flagged")
CTX = Context(themes=THEMES, reviews_by_id=REVIEWS, flagged=[NEVER_MATCHED])

LATE_SHARE = {"tool": "theme_summary", "args": {"theme": "Late delivery"}, "column": "share"}


def render(block, ctx=CTX):
    rendered, errors = render_block(block, ctx)
    assert errors == [], errors
    return rendered


def errors_of(block, ctx=CTX):
    rendered, errors = render_block(block, ctx)
    assert rendered is None
    return " | ".join(errors)


# --- text and placeholders --------------------------------------------------------------------


def test_placeholder_is_filled_from_any_tool_result():
    block = {
        "type": "text",
        "text": "{shared} of late-delivery reviews also mention a damaged box.",
        "values": {
            "shared": {
                "tool": "co_occurrence",
                "args": {"theme": "Late delivery"},
                "row": {"theme": "Damaged box"},
                "column": "share",
            }
        },
        "review_ids": ["R1"],
    }

    assert render(block) == {
        "type": "text",
        "text": "50% of late-delivery reviews also mention a damaged box.",
        "review_ids": ["R1"],
    }


def test_number_typed_directly_is_rejected():
    block = {"type": "text", "text": "About 40% of reviews mention late delivery.", "review_ids": ["R1"]}

    assert "number typed directly" in errors_of(block)


def test_digits_inside_a_product_or_theme_name_are_allowed():
    reviews = {"R1": review("R1", "iPhone 15", "B1", "2026-03-02", 1)}
    ctx = Context(themes=[Theme("Battery 2.0", "problem", (obs("R1", "x"),))], reviews_by_id=reviews)

    render({"type": "highlight", "text": "Fix the iPhone 15 battery first (see Battery 2.0).", "review_ids": ["R1"]}, ctx)


def test_placeholder_without_a_source_is_rejected():
    block = {"type": "text", "text": "Late delivery is {late_share} of reviews.", "review_ids": ["R1"]}

    assert "{late_share}" in errors_of(block)


def test_text_must_cite_existing_reviews():
    assert "review_ids" in errors_of({"type": "text", "text": "Late delivery is common."})
    assert "R9" in errors_of({"type": "text", "text": "Late delivery is common.", "review_ids": ["R9"]})


# --- stat -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value, shown",
    [
        (LATE_SHARE, "40%"),
        ({"tool": "theme_summary", "args": {"theme": "Late delivery"}, "column": "average_rating"}, "1.5"),
        ({"tool": "theme_summary", "args": {"theme": "Late delivery"}, "column": "review_count"}, "2"),
        (
            {
                "tool": "compare_periods",
                "args": {"period_a": ["2026-03-01", "2026-03-31"], "period_b": ["2026-04-01", "2026-04-30"]},
                "row": {"theme": "Late delivery"},
                "column": "change",
            },
            "-100 points",
        ),
    ],
)
def test_stat_value_is_computed_and_formatted_by_code(value, shown):
    assert render({"type": "stat", "label": "Late delivery", "value": value})["value"] == shown


def test_value_needs_exactly_one_matching_row():
    value = {"tool": "crosstab", "args": {"a": "theme", "b": "month"}, "row": {"theme": "Price"}, "column": "reviews"}

    assert "2 rows match" in errors_of({"type": "stat", "label": "Price", "value": value})


# --- tools ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "source, problem",
    [
        ({"tool": "magic"}, "unknown tool"),
        ({"tool": "crosstab", "args": {"a": "theme", "b": "colour"}}, "colour"),
        ({"tool": "crosstab", "args": {"a": "theme"}}, "missing setting 'b'"),
        ("crosstab", "source must look like"),
    ],
)
def test_bad_tool_calls_are_explained(source, problem):
    assert problem in errors_of({"type": "table", "title": "Themes", "source": source})


def test_table_runs_the_tool_and_formats_cells():
    block = {"type": "table", "title": "Problems in happy reviews", "source": {"tool": "theme_summary", "args": {"theme": "Price"}}}

    assert render(block) == {
        "type": "table",
        "title": "Problems in happy reviews",
        "columns": ["theme", "kind", "review_count", "share", "average_rating"],
        "rows": [["Price", "problem", "3", "60%", "1.7"]],
        "total_rows": 1,
    }


# --- charts -----------------------------------------------------------------------------------


def test_line_chart_with_one_series_per_theme():
    block = {
        "type": "line_chart",
        "title": "Themes by month",
        "source": {"tool": "crosstab", "args": {"a": "theme", "b": "month"}},
        "x": "month",
        "y": "reviews",
        "series": "theme",
    }

    chart = render(block)

    series = {s["name"]: s["points"] for s in chart["series"]}
    assert series["Price"] == [["2026-03", 2], ["2026-04", 1]]
    assert series["Damaged box"] == [["2026-03", 1], ["2026-04", 1]]
    assert [s["name"] for s in chart["series"]] == ["Comfort", "Damaged box", "Late delivery", "Price"]


def test_bar_chart_without_series_keeps_the_tools_order():
    block = {
        "type": "bar_chart",
        "title": "Jacket problems",
        "source": {"tool": "crosstab", "args": {"a": "theme", "b": "product", "where": {"product": "Jacket"}}},
        "x": "theme",
        "y": "reviews",
    }

    chart = render(block)

    assert chart["series"] == [{"name": "reviews", "points": [["Price", 3], ["Damaged box", 2], ["Late delivery", 2]]}]


@pytest.mark.parametrize("x, y, problem", [("theme", "colour", "no column 'colour'"), ("theme", "product", "not a number")])
def test_chart_columns_are_checked(x, y, problem):
    block = {"type": "bar_chart", "title": "T", "source": {"tool": "crosstab", "args": {"a": "theme", "b": "product"}}, "x": x, "y": y}

    assert problem in errors_of(block)


# --- quotes -----------------------------------------------------------------------------------


def test_quotes_are_counted_ones_and_marked_when_resolved_by_vote():
    quotes = render({"type": "quotes", "review_ids": ["R4", "R2"]})["quotes"]

    assert quotes == [
        {"review_id": "R4", "theme": "Comfort", "quote": "Comfortable", "resolved_by_vote": True},
        {"review_id": "R2", "theme": "Late delivery", "quote": "Late again", "resolved_by_vote": False},
        {"review_id": "R2", "theme": "Price", "quote": "pricey", "resolved_by_vote": False},
    ]


# --- connection -------------------------------------------------------------------------------


def test_connection_below_the_minimum_is_a_possible_link():
    block = {"type": "connection", "themes": ["Late delivery", "Damaged box"], "text": "Late parcels arrive damaged."}

    rendered = render(block)

    assert rendered["shared_reviews"] == 1
    assert rendered["review_ids"] == ["R1"]
    assert rendered["evidence"] == "possible link, low evidence"


def test_connection_at_the_minimum_is_a_finding(monkeypatch):
    monkeypatch.setattr(ledger, "CONNECTION_MIN_REVIEWS", 2)
    block = {"type": "connection", "themes": ["Late delivery", "Price"], "text": "Late orders feel overpriced."}

    assert render(block)["evidence"] == "finding"


@pytest.mark.parametrize(
    "themes, problem",
    [(["Late delivery", "Comfort"], "share no reviews"), (["Price", "Price"], "two different themes")],
)
def test_connection_needs_two_themes_that_share_reviews(themes, problem):
    assert problem in errors_of({"type": "connection", "themes": themes, "text": "Linked."})


# --- action -----------------------------------------------------------------------------------


def test_action_priority_comes_from_the_ranking():
    block = {"type": "action", "text": "Switch courier.", "themes": ["Late delivery", "Damaged box"], "review_ids": ["R1"]}

    # Problems ranked: Price (3 reviews), Damaged box (2, avg 1.5), Late delivery (2, avg 1.5): name breaks the tie.
    assert render(block)["addresses"] == [
        {"theme": "Damaged box", "kind": "problem", "rank": 2},
        {"theme": "Late delivery", "kind": "problem", "rank": 3},
    ]


def test_unknown_block_type():
    assert "unknown block type" in errors_of({"type": "poem", "text": "Roses are red."})


# --- whole ledger -----------------------------------------------------------------------------


def test_check_blocks_lists_errors_by_block_number():
    blocks = [{"type": "heading", "text": "Delivery"}, {"type": "text", "text": "About 40% of reviews.", "review_ids": ["R1"]}]

    errors = check_blocks(blocks, CTX)

    assert len(errors) == 1
    assert errors[0].startswith("block 2 (text): ")


def test_build_ledger_always_adds_ranking_and_flagged_items():
    blocks = [{"type": "heading", "text": "Delivery"}, {"type": "text", "text": "About 40% of reviews.", "review_ids": ["R1"]}]

    page = build_ledger(blocks, CTX)

    assert page["report"][0] == {"type": "heading", "text": "Delivery"}
    assert page["report"][1]["type"] == "flagged_block"
    assert "number typed directly" in page["report"][1]["errors"][0]

    problems = page["ranking"]["problems"]
    assert [p["theme"] for p in problems] == ["Price", "Damaged box", "Late delivery"]
    assert [p["main"] for p in problems] == [True, False, False], "main list: at least 3 reviews and 1%"
    assert problems[0]["share"] == "60%"
    assert page["ranking"]["strengths"][0]["resolved_by_vote"] == 1

    assert [item["quote"] for item in page["flagged"]] == ["lost it", "made-up quote"]
