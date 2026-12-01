# Tests for ledger.py: checking the report agent's building blocks and building the page data.
import json
from datetime import date

import pytest

from backend.extract import Observation
from backend.ledger import TOOLS, Context, build_ledger, check_blocks, format_value, render_block, resolve_value
from backend.loader import Review
from backend.stats import MAX_ROWS
from backend.themes import Theme
from tests.test_stats_tools import LATE, PATTERN_REVIEWS, PATTERN_THEMES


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


def on_a_page(block):
    """Blocks the agent places must say which page they go on; tests that are not about pages use "issues"."""
    if isinstance(block, dict) and block.get("type") not in ("action", "pattern"):
        return {"page": "issues", **block}
    return block


def render(block, ctx=CTX):
    rendered, errors = render_block(on_a_page(block), ctx)
    assert errors == [], errors
    return rendered


def errors_of(block, ctx=CTX):
    rendered, errors = render_block(on_a_page(block), ctx)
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
        # What each number covers, worked out by code from its source: shown to the manager next to the text.
        "numbers": [{
            "value": "50%", "covers": "theme = Late delivery; theme = Damaged box",
            "meaning": "share of reviews mentioning Late delivery that also mention Damaged box",
        }],
        "page": "issues",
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
        "page": "issues",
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


# --- pattern: a theme that is more common in a group (cross-analysis finding) -------------------------
# Uses the 20 reviews of the tools tests: 6 of the 8 late-delivery reviews mention a damaged box, 1 of the other 12.

PATTERN_CTX = Context(themes=PATTERN_THEMES, reviews_by_id=PATTERN_REVIEWS)


def pattern(theme, group=LATE, text="Damaged boxes come with late deliveries."):
    return {"type": "pattern", "theme": theme, "group": group, "text": text}


def test_strong_pattern_shows_its_evidence():
    rendered = render(pattern("Damaged box"), PATTERN_CTX)

    assert rendered["page"] == "patterns"
    assert rendered["grade"] == "strong"
    # One statement a manager can read without comparing numbers; the figures behind it stay for checking.
    assert rendered["comparison"] == '"Damaged box" is 9.0× more common in reviews mentioning Late delivery'
    assert rendered["detail"] == "75% of reviews mentioning Late delivery vs 8% of other reviews"
    assert rendered["lift"] == "9.0× more common"
    assert rendered["chance"] == "unlikely to be chance"
    assert rendered["support"] == 6
    assert rendered["review_ids"] == ["R01", "R02", "R03", "R04", "R05", "R06"]
    assert [q["review_id"] for q in rendered["quotes"]] == ["R01", "R02"], "up to 2 checked quotes, by code"
    assert rendered["text"] == "Damaged boxes come with late deliveries."


def test_pattern_with_few_reviews_is_shown_as_possible():
    assert render(pattern("Price"), PATTERN_CTX)["grade"] == "possible"


def test_theme_no_more_common_in_the_group_is_sent_back():
    assert "not a pattern" in errors_of(pattern("Comfort"), PATTERN_CTX)


def test_patterns_are_listed_strongest_first():
    blocks = [pattern("Price"), {"type": "heading", "text": "Patterns", "page": "patterns"}, pattern("Damaged box")]

    summary = build_ledger(blocks, PATTERN_CTX)["patterns"]

    assert [(p["theme"], p["grade"], p["block"]) for p in summary] == [("Damaged box", "strong", 2), ("Price", "possible", 0)]


# --- action -----------------------------------------------------------------------------------


def test_action_priority_comes_from_the_ranking():
    block = {"type": "action", "title": "Switch courier", "text": "Switch courier.", "themes": ["Late delivery", "Damaged box"], "review_ids": ["R1"]}

    # Problems ranked: Price (3 reviews), Damaged box (2, avg 1.5), Late delivery (2, avg 1.5): name breaks the tie.
    assert render(block)["addresses"] == [
        {"theme": "Damaged box", "kind": "problem", "rank": 2},
        {"theme": "Late delivery", "kind": "problem", "rank": 3},
    ]


def test_unknown_block_type():
    assert "unknown block type" in errors_of({"type": "poem", "text": "Roses are red."})


# --- whole ledger -----------------------------------------------------------------------------


TWO_BLOCKS = [
    {"type": "heading", "text": "Delivery", "page": "issues"},
    {"type": "text", "text": "About 40% of reviews.", "review_ids": ["R1"], "page": "issues"},
]


def test_check_blocks_lists_errors_by_block_number():
    blocks = TWO_BLOCKS

    errors = check_blocks(blocks, CTX)

    assert len(errors) == 1
    assert errors[0].startswith("block 2 (text): ")


def test_build_ledger_always_adds_ranking_and_flagged_items():
    page = build_ledger(TWO_BLOCKS, CTX)

    assert page["report"][0] == {"type": "heading", "text": "Delivery", "page": "issues"}
    assert page["report"][1]["type"] == "flagged_block"
    assert page["report"][1]["page"] == "issues", "a flagged block stays on its page"
    assert "number typed directly" in page["report"][1]["errors"][0]

    problems = page["ranking"]["problems"]
    assert [p["theme"] for p in problems] == ["Price", "Damaged box", "Late delivery"]
    assert [p["main"] for p in problems] == [True, False, False], "main list: at least 3 reviews and 1%"
    assert problems[0]["share"] == "60%"
    assert page["ranking"]["strengths"][0]["resolved_by_vote"] == 1

    assert [item["quote"] for item in page["flagged"]] == ["lost it", "made-up quote"]
    assert [item["page"] for item in page["flagged"]] == ["issues", "issues"], "flagged problems go on the issues page"


# --- pages: the agent says where each block goes; code checks it ---------------------------------------


@pytest.mark.parametrize("page", ["issues", "strengths", "patterns"])
def test_block_goes_on_the_page_the_agent_chose(page):
    rendered, errors = render_block({"type": "heading", "text": "Delivery", "page": page}, CTX)

    assert errors == [] and rendered["page"] == page


@pytest.mark.parametrize("page", [None, "home", "actions"])
def test_block_needs_a_valid_page(page):
    rendered, errors = render_block({"type": "heading", "text": "Delivery", "page": page}, CTX)

    assert rendered is None and "page" in errors[0]


def test_action_and_pattern_blocks_have_fixed_pages():
    action = {"type": "action", "title": "Switch courier", "text": "Switch courier.", "themes": ["Late delivery"], "review_ids": ["R1"]}

    assert render_block(action, CTX)[0]["page"] == "actions"
    assert render_block(pattern("Damaged box"), PATTERN_CTX)[0]["page"] == "patterns"
    assert "actions page" in " ".join(render_block({**action, "page": "issues"}, CTX)[1])
    assert "patterns page" in " ".join(render_block({**pattern("Damaged box"), "page": "issues"}, PATTERN_CTX)[1])


def test_flagged_strength_goes_on_the_strengths_page():
    ctx = Context(themes=THEMES, reviews_by_id=REVIEWS, flagged=[Observation("R3", "strength", "t", "nice", "flagged")])

    assert build_ledger([], ctx)["flagged"][-1]["page"] == "strengths"


# --- result references: a block cites a tool result the agent got in this run ------------------


def test_source_can_cite_a_tool_result_from_this_run():
    ctx = Context(themes=THEMES, reviews_by_id=REVIEWS, calls={"t1": {"tool": "theme_summary", "args": {"theme": "Late delivery"}}})

    assert render({"type": "stat", "label": "Late delivery", "value": {"ref": "t1", "column": "share"}}, ctx)["value"] == "40%"
    assert render({"type": "table", "title": "Late delivery", "source": {"ref": "t1"}}, ctx)["rows"] == [
        ["Late delivery", "problem", "2", "40%", "1.5"]
    ]


def test_unknown_result_reference_is_rejected():
    assert "no tool result 't9'" in errors_of({"type": "table", "title": "Themes", "source": {"ref": "t9"}})


@pytest.mark.parametrize(
    "column, value, shown",
    [
        ("share", 0.35, "35%"),
        ("share_a", 0.5, "50%"),
        ("shared_reviews", 2, "2"),  # a count whose name starts with "share": found in the first real run as "200%"
        ("change", -0.25, "-25 points"),
        ("average_rating", 4.75, "4.8"),
    ],
)
def test_format_value(column, value, shown):
    assert format_value(column, value) == shown


def test_chart_of_shared_reviews_is_not_drawn_as_a_share():
    block = {"type": "bar_chart", "title": "Overlap", "source": {"tool": "co_occurrence", "args": {"theme": "Late delivery"}},
             "x": "theme", "y": "shared_reviews"}

    assert render(block)["y_unit"] == "number"


# --- scope: what a number covers, declared by the agent and checked by code ---------------------------
# First real run: a number from a table filtered to one product was written as if it covered the whole theme.

JACKET_ONLY = {"t1": {"tool": "crosstab", "args": {"a": "theme", "b": "product", "where": {"product": "Jacket"}}}}


def late_count(scope):
    return {"ref": "t1", "row": {"theme": "Late delivery"}, "column": "reviews", "scope": scope}


def test_scope_that_forgets_a_filter_is_rejected_with_the_real_scope():
    ctx = Context(themes=THEMES, reviews_by_id=REVIEWS, calls=JACKET_ONLY)
    block = {"type": "text", "text": "Late delivery has {n} reviews.", "values": {"n": late_count([{"field": "theme", "value": "Late delivery"}])}, "review_ids": ["R1"]}

    assert "covers product = Jacket; theme = Late delivery" in errors_of(block, ctx)


def test_matching_scope_passes_in_any_order_and_case_and_is_shown():
    ctx = Context(themes=THEMES, reviews_by_id=REVIEWS, calls=JACKET_ONLY)
    scope = [{"field": "theme", "value": "late delivery"}, {"field": "product", "value": "Jacket"}]
    block = {"type": "text", "text": "Late delivery has {n} Jacket reviews.", "values": {"n": late_count(scope)}, "review_ids": ["R1"]}

    rendered = render(block, ctx)

    assert rendered["text"] == "Late delivery has 2 Jacket reviews."
    assert rendered["numbers"] == [{
        "value": "2", "covers": "product = Jacket; theme = Late delivery",
        "meaning": "number of Jacket reviews that mention Late delivery",
    }]


def test_stat_shows_its_scope_including_periods():
    value = {
        "tool": "compare_periods",
        "args": {"period_a": ["2026-03-01", "2026-03-31"], "period_b": ["2026-04-01", "2026-04-30"]},
        "row": {"theme": "Late delivery"},
        "column": "change",
    }

    assert render({"type": "stat", "label": "Late delivery", "value": value})["covers"] == (
        "period_a = 2026-03-01 to 2026-03-31; period_b = 2026-04-01 to 2026-04-30; theme = Late delivery"
    )


# --- reasons, plain words for managers --------------------------------------------------------------------


def test_flagged_items_carry_their_reason():
    ctx = Context(themes=THEMES, reviews_by_id=REVIEWS, flagged=[Observation("R4", "problem", "t", "made-up", "flagged", "quote not found in the review")])

    flagged = build_ledger([], ctx)["flagged"]

    assert flagged[-1]["reason"] == "quote not found in the review"
    assert flagged[0]["reason"] == "could not be checked", "an item flagged without a recorded reason still gets one"


def test_failed_block_has_a_plain_reason_and_a_page():
    page = build_ledger([{"type": "text", "text": "About 40% of reviews.", "review_ids": ["R1"]}], CTX)

    [block] = page["report"]
    assert block["type"] == "flagged_block"
    assert block["reason"] == "This part of the report could not be checked against the reviews, so it is not shown."
    assert block["page"] == "issues", "a failed block with no valid page still has somewhere to go"
    assert block["errors"], "the technical errors are kept for the team"


# --- actions: a short title and checked quotes from the reviews behind them -----------------------------


def action(**fields):
    return {"type": "action", "title": "Switch courier", "text": "Switch courier.", "themes": ["Late delivery"], "review_ids": ["R1"], **fields}


def test_action_shows_its_title_and_checked_quotes_from_its_themes():
    rendered = render(action(review_ids=["R1", "R2"]))

    assert rendered["title"] == "Switch courier"
    assert rendered["quotes"] == [
        {"review_id": "R1", "theme": "Late delivery", "quote": "Arrived late", "resolved_by_vote": False},
        {"review_id": "R2", "theme": "Late delivery", "quote": "Late again", "resolved_by_vote": False},
    ]


def test_action_needs_a_title_without_numbers():
    assert "title" in errors_of(action(title=None))
    assert "number typed directly" in errors_of(action(title="Fix 3 things"))


def test_action_whose_reviews_do_not_mention_its_themes_is_sent_back():
    # R3 and R4 are about Comfort, not Late delivery.
    assert "none of the cited reviews" in errors_of(action(review_ids=["R3", "R4"]))


# --- review texts and totals for the page --------------------------------------------------------------------


def test_page_data_lists_the_counted_quotes_of_each_review_by_theme():
    # The page hides evidence until a card is clicked; then it shows each review with its quotes for that card.
    page = build_ledger([], CTX)

    assert page["evidence"]["R1"] == [
        {"theme": "Late delivery", "quote": "Arrived late"},
        {"theme": "Damaged box", "quote": "box was crushed"},
        {"theme": "Price", "quote": "too expensive"},
    ]
    assert page["evidence"]["R4"] == [{"theme": "Comfort", "quote": "Comfortable"}], "resolved by vote counts; flagged does not"
    assert {"theme": "Damaged box", "quote": "lost it"} not in page["evidence"]["R2"], "a flagged quote is never evidence"
    assert set(page["evidence"]) <= set(page["reviews"]), "every review with evidence can be opened"


def test_page_data_has_the_reviews_it_refers_to_without_buyers():
    page = build_ledger([], CTX)

    assert page["totals"] == {
        "reviews_analysed": 5, "smaller_problems": 2, "smaller_strengths": 1, "needs_checking": 2, "failed_actions": 0,
        "impact_note": "Based on fewer than 30 reviews: the rating impacts are rough estimates.",
    }
    assert page["reviews"]["R1"] == {"product": "Jacket", "date": "2026-03-02", "rating": 1, "comment": "x"}
    assert "buyer_key" not in page["reviews"]["R1"]
    assert set(page["reviews"]) == {"R1", "R2", "R3", "R4", "R5"}, "every review the ranking or flagged items cite"


# --- charts: units, no silently cut data, no skipped months -----------------------------------------------------


@pytest.mark.parametrize(
    "tool, args, y, unit",
    [
        ("co_occurrence", {"theme": "Late delivery"}, "share", "percent"),
        ("co_occurrence", {"theme": "Late delivery"}, "shared_reviews", "number"),
        ("compare_periods", {"period_a": ["2026-03-01", "2026-03-31"], "period_b": ["2026-04-01", "2026-04-30"]}, "change", "points"),
    ],
)
def test_chart_says_its_unit(tool, args, y, unit):
    block = {"type": "bar_chart", "title": "T", "source": {"tool": tool, "args": args}, "x": "theme", "y": y}

    assert render(block)["y_unit"] == unit


def test_chart_from_a_cut_table_is_sent_back():
    many = [Theme(f"Theme {i:02}", "problem", (obs("R1", "x"),)) for i in range(MAX_ROWS + 5)]
    ctx = Context(themes=many, reviews_by_id=REVIEWS)
    block = {"type": "bar_chart", "title": "T", "source": {"tool": "crosstab", "args": {"a": "theme", "b": "product"}}, "x": "theme", "y": "reviews"}

    assert f"only the first {MAX_ROWS} of {MAX_ROWS + 5} rows" in errors_of(block, ctx)


def test_month_line_chart_shows_empty_months_as_zero():
    reviews = {"R1": review("R1", "Jacket", "B1", "2026-01-10", 1), "R2": review("R2", "Jacket", "B2", "2026-03-05", 2)}
    ctx = Context(themes=[Theme("Late", "problem", (obs("R1", "x"), obs("R2", "x")))], reviews_by_id=reviews)
    block = {"type": "line_chart", "title": "Late by month", "source": {"tool": "crosstab", "args": {"a": "theme", "b": "month"}},
             "x": "month", "y": "reviews", "series": "theme"}

    assert render(block, ctx)["series"] == [{"name": "Late", "points": [["2026-01", 1], ["2026-02", 0], ["2026-03", 1]]}]


def test_ranking_entries_carry_checked_quotes_for_the_cards():
    # The Issues and Strengths cards show a review with its quote highlighted.
    page = build_ledger([], CTX)

    late = next(p for p in page["ranking"]["problems"] if p["theme"] == "Late delivery")
    assert late["quotes"] == [
        {"review_id": "R1", "quote": "Arrived late", "resolved_by_vote": False},
        {"review_id": "R2", "quote": "Late again", "resolved_by_vote": False},
    ]
    comfort = page["ranking"]["strengths"][0]
    assert comfort["quotes"][1] == {"review_id": "R4", "quote": "Comfortable", "resolved_by_vote": True}


# --- readable at a glance: short insights, few of them, small tables, pie charts --------------------------


def words(n):
    return " ".join(["word"] * n)


def test_insight_of_at_most_forty_words_passes():
    render({"type": "text", "text": words(40), "review_ids": ["R1"]})


def test_insight_over_forty_words_is_sent_back():
    assert "too long" in errors_of({"type": "highlight", "text": words(41), "review_ids": ["R1"]})


def test_at_most_six_insights_per_page():
    blocks = [{"type": "heading", "text": "Fit", "page": "issues"}] + [
        {"type": "text", "text": "Fit complaints recur.", "review_ids": ["R1"], "page": "issues"} for _ in range(7)
    ] + [{"type": "text", "text": "Customers like comfort.", "review_ids": ["R3"], "page": "strengths"}]

    errors = check_blocks(blocks, CTX)

    assert len(errors) == 1, "headings and other pages do not count"
    assert errors[0].startswith("block 8 (text): ") and "already has 6 insights" in errors[0]


def test_table_of_more_than_eight_rows_is_sent_back():
    many = [Theme(f"Theme {i:02}", "problem", (obs("R1", "x"),)) for i in range(10)]
    ctx = Context(themes=many, reviews_by_id=REVIEWS)
    block = {"type": "table", "title": "All themes", "source": {"tool": "crosstab", "args": {"a": "theme", "b": "product"}}}

    assert "at most 8 rows" in errors_of(block, ctx)


# Pie charts: R09-R20 are Jacket reviews in the pattern data. Theme A is in 6 of them, B in 5, ... F in 1.
PIE_THEMES = [
    Theme(name, "problem", tuple(obs(f"R{n:02}", "x") for n in range(9, 9 + count)))
    for name, count in [("A", 6), ("B", 5), ("C", 4), ("D", 3), ("E", 2), ("F", 1)]
]
PIE_CTX = Context(themes=PIE_THEMES, reviews_by_id=PATTERN_REVIEWS)
JACKET_PIE = {
    "type": "pie_chart",
    "title": "Jacket problems",
    "source": {"tool": "crosstab", "args": {"a": "theme", "b": "product", "where": {"product": "Jacket"}}},
    "x": "theme",
    "y": "reviews",
}


def test_pie_shows_the_top_four_and_adds_up_the_rest_as_other():
    pie = render(JACKET_PIE, PIE_CTX)

    assert [(s["label"], s["value"], s["share"]) for s in pie["slices"]] == [
        ("A", 6, "29%"), ("B", 5, "24%"), ("C", 4, "19%"), ("D", 3, "14%"), ("Other", 3, "14%"),
    ]
    assert pie["total"] == 21
    assert "one review can mention several" in pie["caption"], "slices are shares of mentions, not of reviews"


def test_pie_with_four_slices_or_fewer_has_no_other():
    ctx = Context(themes=PIE_THEMES[:3], reviews_by_id=PATTERN_REVIEWS)

    assert [s["label"] for s in render(JACKET_PIE, ctx)["slices"]] == ["A", "B", "C"]


def test_pie_needs_counts_not_shares():
    block = {"type": "pie_chart", "title": "Overlap", "source": {"tool": "co_occurrence", "args": {"theme": "Late delivery"}},
             "x": "theme", "y": "share"}

    assert "counts" in errors_of(block)


def test_pie_from_a_cut_table_is_sent_back():
    many = [Theme(f"Theme {i:02}", "problem", (obs("R1", "x"),)) for i in range(MAX_ROWS + 5)]
    block = {"type": "pie_chart", "title": "T", "source": {"tool": "crosstab", "args": {"a": "theme", "b": "product"}}, "x": "theme", "y": "reviews"}

    assert "Other" in errors_of(block, Context(themes=many, reviews_by_id=REVIEWS))


def test_main_flags_in_the_page_data_follow_the_top_six_rule():
    themes = [Theme(f"T{i}", "problem", tuple(obs(f"R{n:02}", "x") for n in range(1, 4 + i))) for i in range(7)]

    problems = build_ledger([], Context(themes=themes, reviews_by_id=PATTERN_REVIEWS))["ranking"]["problems"]

    assert [p["main"] for p in problems] == [True] * 6 + [False]


# --- chart labels: ready to show, so the page never calculates --------------------------------------------------


@pytest.mark.parametrize(
    "tool, args, y, labels",
    [
        ("co_occurrence", {"theme": "Late delivery"}, "share", {"Price": "100%", "Damaged box": "50%"}),
        ("co_occurrence", {"theme": "Late delivery"}, "shared_reviews", {"Price": "2", "Damaged box": "1"}),
        (
            "compare_periods",
            {"period_a": ["2026-03-01", "2026-03-31"], "period_b": ["2026-04-01", "2026-04-30"]},
            "change",
            {"Late delivery": "-100 points", "Price": "-67 points", "Damaged box": "-17 points", "Comfort": "+67 points"},
        ),
        ("theme_summary", {"theme": "Late delivery"}, "average_rating", {"Late delivery": "1.5"}),
    ],
)
def test_every_chart_value_has_a_ready_label(tool, args, y, labels):
    chart = render({"type": "bar_chart", "title": "T", "source": {"tool": tool, "args": args}, "x": "theme", "y": y})

    [series] = chart["series"]
    [series_labels] = chart["labels"]
    assert len(series_labels) == len(series["points"])
    assert {point[0]: label for point, label in zip(series["points"], series_labels)} == labels


def test_chart_labels_follow_each_series_including_filled_months():
    reviews = {"R1": review("R1", "Jacket", "B1", "2026-01-10", 1), "R2": review("R2", "Jacket", "B2", "2026-03-05", 2)}
    themes = [Theme("Late", "problem", (obs("R1", "x"), obs("R2", "x"))), Theme("Torn", "problem", (obs("R2", "y"),))]
    block = {"type": "line_chart", "title": "By month", "source": {"tool": "crosstab", "args": {"a": "theme", "b": "month"}},
             "x": "month", "y": "reviews", "series": "theme"}

    chart = render(block, Context(themes=themes, reviews_by_id=reviews))

    assert [s["name"] for s in chart["series"]] == ["Late", "Torn"]
    assert chart["labels"] == [["1", "0", "1"], ["0", "0", "1"]]


# --- ranking: up to two checked quotes and a code-worked rank per theme -----------------------------------------


def test_ranking_themes_carry_up_to_two_checked_quotes():
    ranking = build_ledger([], CTX)["ranking"]

    quotes = {entry["theme"]: entry["quotes"] for entry in ranking["problems"] + ranking["strengths"]}
    assert quotes["Price"] == [
        {"review_id": "R1", "quote": "too expensive", "resolved_by_vote": False},
        {"review_id": "R2", "quote": "pricey", "resolved_by_vote": False},
    ], "three reviews behind the theme, two quotes shown"
    assert [q["quote"] for q in quotes["Damaged box"]] == ["box was crushed", "Box crushed"], "never the flagged quote"
    assert [q["resolved_by_vote"] for q in quotes["Comfort"]] == [False, True]


@pytest.mark.parametrize(
    "observations, shown",
    [
        # Two different reviews come before two quotes from the same one.
        ((obs("R2", "second review"), obs("R1", "first"), obs("R1", "again")), ["first", "second review"]),
        # With one review only, it may give both quotes.
        ((obs("R1", "first"), obs("R1", "again")), ["first", "again"]),
        # The same quote twice is shown once.
        ((obs("R1", "first"), obs("R1", "first")), ["first"]),
    ],
)
def test_ranking_quotes_come_from_different_reviews_first(observations, shown):
    ctx = Context(themes=[Theme("Late", "problem", observations)], reviews_by_id=REVIEWS)

    [theme] = build_ledger([], ctx)["ranking"]["problems"]

    assert [q["quote"] for q in theme["quotes"]] == shown


def test_ranking_themes_have_a_rank_worked_out_by_code():
    ranking = build_ledger([], CTX)["ranking"]

    assert [(p["theme"], p["rank"]) for p in ranking["problems"]] == [("Price", 1), ("Damaged box", 2), ("Late delivery", 3)]
    assert [(s["theme"], s["rank"]) for s in ranking["strengths"]] == [("Comfort", 1)], "strengths are ranked on their own"


# --- totals the page shows --------------------------------------------------------------------------------------


def test_totals_count_smaller_topics_items_to_check_and_failed_actions():
    blocks = [
        action(),
        action(review_ids=["R3", "R4"]),  # fails: its reviews do not mention its theme
        action(title=None),  # fails: no title
        {"type": "text", "text": "About 40% of reviews.", "review_ids": ["R1"], "page": "issues"},  # fails, not an action
    ]

    assert build_ledger(blocks, CTX)["totals"] == {
        "reviews_analysed": 5,
        "smaller_problems": 2,  # Damaged box and Late delivery are below the main-list threshold
        "smaller_strengths": 1,  # Comfort
        "needs_checking": 2,  # "lost it" and the quote that never matched
        "failed_actions": 2,
        "impact_note": "Based on fewer than 30 reviews: the rating impacts are rough estimates.",  # 5 reviews
    }


# --- actions: in priority order, decided by code ----------------------------------------------------------------


def test_actions_are_sorted_by_the_rank_of_their_highest_theme():
    # Problem ranks: Price 1, Damaged box 2, Late delivery 3. Strength rank: Comfort 1. The agent writes them backwards.
    blocks = [
        action(title="Keep comfort", themes=["Comfort"], review_ids=["R3"]),
        action(title="Broken", review_ids=["R3", "R4"]),  # fails
        {"type": "heading", "text": "Delivery", "page": "issues"},
        action(title="Switch courier"),  # Late delivery
        action(title="Review prices", themes=["Late delivery", "Price"], review_ids=["R5"]),
    ]

    report = build_ledger(blocks, CTX)["report"]

    assert report[2]["type"] == "heading", "blocks on other pages keep their places"
    actions = [b for b in report if b["page"] == "actions"]
    assert [b["title"] for b in actions] == ["Review prices", "Switch courier", "Keep comfort", "Broken"]
    assert [b["type"] for b in actions] == ["action", "action", "action", "flagged_block"], "the failed action comes last"


@pytest.mark.parametrize("written", [["Alpha", "Beta"], ["Beta", "Alpha"]])
def test_actions_tied_on_rank_are_ordered_by_title_whatever_order_the_agent_used(written):
    blocks = [action(title=title, themes=["Price"]) for title in written]

    assert [b["title"] for b in build_ledger(blocks, CTX)["report"]] == ["Alpha", "Beta"]


# --- failed actions: shown, marked "needs checking", never counted ----------------------------------------------


def failed_action(ctx=CTX, **fields):
    [block] = build_ledger([action(**fields)], ctx)["report"]
    assert block["type"] == "flagged_block" and block["page"] == "actions"
    return block


def shown(block):
    """Everything about a block that is for the manager: all but the technical errors kept for the team."""
    return json.dumps({key: value for key, value in block.items() if key != "errors"}, ensure_ascii=False)


def test_failed_action_keeps_its_title_themes_reviews_and_text():
    block = failed_action(review_ids=["R3", "R4"])  # its reviews do not mention its theme

    assert block["title"] == "Switch courier"
    assert block["addresses"] == [{"theme": "Late delivery", "kind": "problem", "rank": 3}]
    assert block["review_ids"] == ["R3", "R4"]
    assert block["text"] == "Switch courier." and block["numbers"] == []
    assert block["reason"] == "No checked quote from its reviews supports it."
    assert block["errors"], "the technical errors are kept for the team"
    assert "quotes" not in block


def test_failed_action_stays_out_of_every_count_but_failed_actions():
    without = build_ledger([action()], CTX)
    with_failed = build_ledger([action(), action(title="Broken", themes=["Price"], review_ids=["R3"])], CTX)

    assert with_failed["totals"] == {**without["totals"], "failed_actions": 1}
    for part in ("ranking", "patterns", "flagged"):
        assert with_failed[part] == without[part]


def test_failed_action_reviews_can_be_opened():
    page = build_ledger([action(themes=["Comfort"], review_ids=["R5"])], Context(themes=THEMES[2:3], reviews_by_id=REVIEWS))

    assert "R5" in page["reviews"]


@pytest.mark.parametrize(
    "text",
    ["Cut late deliveries by 40%.", "Cut {share} of delays within 40 days."],
)
def test_failed_action_with_a_typed_number_hides_its_text(text):
    block = failed_action(text=text, values={"share": LATE_SHARE})

    assert "text" not in block and "numbers" not in block
    assert "40" not in shown(block)
    assert block["title"] == "Switch courier", "a title without a number is kept"
    assert block["addresses"] and block["review_ids"] == ["R1"]
    assert block["reason"] == "The AI typed a number that was not checked against the reviews, so the text is hidden."


def test_failed_action_with_a_number_typed_in_its_title_hides_title_and_text():
    block = failed_action(title="Fix 3 things", text="Start with the courier.")

    assert block["title"] is None and "text" not in block
    assert "Fix 3" not in shown(block) and "Start with" not in shown(block)
    assert block["addresses"] and block["review_ids"] == ["R1"]
    assert block["reason"] == "The AI typed a number that was not checked against the reviews, so the text is hidden."


@pytest.mark.parametrize(
    "fields",
    [
        {"text": "Late delivery is {share} of reviews."},  # no source
        {"text": "Late delivery is {share} of reviews.", "values": {"share": {**LATE_SHARE, "column": "nothing"}}},
        {  # a real number, but the agent says it covers something else
            "text": "Late delivery is {share} of Boots reviews.",
            "values": {"share": {**LATE_SHARE, "scope": [{"field": "product", "value": "Boots"}]}},
        },
    ],
)
def test_failed_action_with_a_number_that_cannot_be_checked_hides_its_text(fields):
    block = failed_action(**fields)

    assert "text" not in block and "numbers" not in block
    assert block["title"] == "Switch courier"
    assert block["reason"] == "A number in the text could not be checked, so the text is hidden."


def test_failed_action_keeps_text_whose_numbers_were_checked():
    block = failed_action(text="Late delivery is {share} of reviews.", values={"share": LATE_SHARE}, review_ids=["R3"])

    assert block["text"] == "Late delivery is 40% of reviews."
    assert block["numbers"] == [
        {"value": "40%", "covers": "theme = Late delivery", "meaning": "share of reviews that mention Late delivery"}
    ]


def test_failed_action_leaves_out_themes_and_reviews_that_are_not_in_the_data():
    block = failed_action(themes=["Late delivery", "Refunds in 2 days"], review_ids=["R1", "R99", "R1"])

    assert [a["theme"] for a in block["addresses"]] == ["Late delivery"]
    assert block["review_ids"] == ["R1"]
    assert "R99" not in shown(block) and "Refunds" not in shown(block)


@pytest.mark.parametrize(
    "fields, reason",
    [
        ({"review_ids": ["R1", "R99"]}, "It cites a review that is not in the file."),
        ({"themes": ["Late delivery", "Refunds"]}, "It names a theme that was not found in the reviews."),
        ({"title": None}, "Its title, text, themes or reviews are missing."),
        ({"text": ""}, "Its title, text, themes or reviews are missing."),
        ({"review_ids": []}, "Its title, text, themes or reviews are missing."),
        ({"page": "issues"}, "It did not pass the checks."),
    ],
)
def test_failed_action_says_in_plain_words_what_failed(fields, reason):
    assert failed_action(**fields)["reason"] == reason


def test_failed_action_on_a_theme_with_no_counted_reviews_keeps_it_without_a_rank():
    unsure = Theme("Smell", "problem", (obs("R5", "smells", status="flagged"),))
    ctx = Context(themes=[*THEMES, unsure], reviews_by_id=REVIEWS)

    block = failed_action(ctx, themes=["Smell", "Late delivery"])

    assert block["addresses"] == [
        {"theme": "Late delivery", "kind": "problem", "rank": 3},
        {"theme": "Smell", "kind": "problem", "rank": None},
    ]
    assert block["reason"] == "A theme it addresses has no counted reviews."


def test_badly_formed_action_is_still_shown_safely():
    [block] = build_ledger([{"type": "action", "title": 5, "themes": "Late delivery", "review_ids": [{"id": "R1"}]}], CTX)["report"]

    assert block["type"] == "flagged_block" and block["page"] == "actions"
    assert block["title"] is None and block["addresses"] == [] and block["review_ids"] == [] and "text" not in block
    assert block["reason"] == "Its title, text, themes or reviews are missing."


def test_failed_actions_come_last_in_order_of_theme_rank():
    # Problem ranks: Price 1, Late delivery 3. The agent writes the lower rank first and a nameless one before both.
    blocks = [
        action(title="Nameless", themes=["Refunds"]),
        action(title="Late fix", review_ids=["R3"]),
        action(title="Price fix", themes=["Price"], review_ids=["R3"]),
        action(title="Keep comfort", themes=["Comfort"], review_ids=["R3"]),
    ]

    report = build_ledger(blocks, CTX)["report"]

    assert [b["title"] for b in report] == ["Keep comfort", "Price fix", "Late fix", "Nameless"]


# --- what each number means, in plain words, worked out by code ------------------------------------------------

MEANING_REVIEWS = {
    r.id: r
    for r in [
        review("M1", "Jacket", "B1", "2026-03-01", 1),
        review("M2", "Jacket", "B1", "2026-03-01", 5),
        review("M3", "Jacket", "B1", "2026-03-01", 5),
        review("M4", "Boots", "B2", "2026-03-30", 1),
        review("M5", "Boots", "", "2026-03-30", 4),
        review("M6", "Boots", "", "2026-03-30", 4),
        review("M7", "Boots", "", "2026-03-30", 3),
    ]
}
MEANING_THEMES = [
    Theme("Smell", "problem", tuple(obs(i, "smells") for i in ("M1", "M2", "M4", "M5", "M6"))),
    Theme("Fit", "problem", (obs("M4", "tight"),)),
    Theme("Warmth", "strength", (obs("M1", "warm", "strength"), obs("M3", "warm", "strength"))),
]
MEANING_CTX = Context(themes=MEANING_THEMES, reviews_by_id=MEANING_REVIEWS)
MARCH_FIRST, MARCH_LAST = ["2026-03-01", "2026-03-15"], ["2026-03-16", "2026-03-31"]
LOW_STARS = {"kind": "rating", "value": "1-2", "start": None, "end": None}


def meaning(tool, args, row, column, ctx=MEANING_CTX):
    return resolve_value({"tool": tool, "args": args, "row": row, "column": column}, ctx)[2]


@pytest.mark.parametrize(
    "tool, args, row, column, words",
    [
        ("theme_summary", {"theme": "Smell"}, None, "share", "share of reviews that mention Smell"),
        ("theme_summary", {"theme": "Smell"}, None, "review_count", "number of reviews that mention Smell"),
        ("theme_summary", {"theme": "Smell"}, None, "average_rating", "average rating of reviews that mention Smell"),
        ("co_occurrence", {"theme": "Smell"}, {"theme": "Fit"}, "share", "share of reviews mentioning Smell that also mention Fit"),
        ("co_occurrence", {"theme": "Smell"}, {"theme": "Fit"}, "shared_reviews", "number of reviews that mention both Smell and Fit"),
        ("crosstab", {"a": "theme", "b": "product"}, {"theme": "Smell", "product": "Boots"}, "reviews",
         "number of Boots reviews that mention Smell"),
        # The row alone picks Fit's only product; the meaning still names it.
        ("crosstab", {"a": "theme", "b": "product"}, {"theme": "Fit"}, "reviews", "number of Boots reviews that mention Fit"),
        ("crosstab", {"a": "theme", "b": "month", "where": {"product": "Jacket"}}, {"theme": "Smell"}, "reviews",
         "number of Jacket reviews written in 2026-03 that mention Smell"),
        ("crosstab", {"a": "rating", "b": "buyer_type", "where": {"theme": "Smell"}}, {"rating": "1", "buyer_type": "returning"}, "reviews",
         "number of reviews rated 1 by returning buyers that mention Smell"),
        ("crosstab", {"a": "theme", "b": "product", "where": {"theme": "Smell"}}, {"theme": "Fit", "product": "Boots"}, "reviews",
         "number of Boots reviews that mention Fit and Smell"),
        ("compare_periods", {"period_a": MARCH_FIRST, "period_b": MARCH_LAST}, {"theme": "Smell"}, "reviews_a",
         "number of reviews from 2026-03-01 to 2026-03-15 that mention Smell"),
        ("compare_periods", {"period_a": MARCH_FIRST, "period_b": MARCH_LAST}, {"theme": "Smell"}, "share_b",
         "share of reviews from 2026-03-16 to 2026-03-31 that mention Smell"),
        ("compare_periods", {"period_a": MARCH_FIRST, "period_b": MARCH_LAST}, {"theme": "Smell"}, "change",
         "change in the share of reviews that mention Smell between two periods: 2026-03-01 to 2026-03-15, then 2026-03-16 to 2026-03-31"),
        ("contrast_products", {"problem_theme": "Smell", "strength_theme": "Warmth"}, {"product": "Jacket"}, "strength_reviews",
         "number of Jacket reviews that mention Warmth"),
        ("contrast_products", {"problem_theme": "Smell", "strength_theme": "Warmth"}, {"product": "Jacket"}, "problem_reviews",
         "number of Jacket reviews that mention Smell"),
        ("silent_reviews", {}, {"product": "Boots"}, "share", "share of Boots reviews rated 3 with no problem or strength mentioned"),
        ("silent_reviews", {}, {"product": "Boots"}, "reviews", "number of Boots reviews rated 3"),
        ("rating_mismatch", {}, {"theme": "Smell"}, "share", "share of reviews mentioning Smell that are rated 4 or 5"),
        ("rating_mismatch", {}, {"theme": "Warmth"}, "mismatched_reviews", "number of reviews rated 1 or 2 that mention Warmth"),
        ("rating_mismatch", {}, {"theme": "Smell"}, "theme_reviews", "number of reviews that mention Smell"),
        ("emerging_themes", {"window_days": 10}, {"theme": "Smell"}, "recent_reviews",
         "number of reviews that mention Smell in the last 10 days up to the newest review"),
        ("emerging_themes", {"window_share": 0.3}, {"theme": "Smell"}, "previous_reviews",
         "number of reviews that mention Smell in the period of the same length just before the last 30% of the time the reviews cover"),
        ("emerging_themes", {"window_days": 10}, {"theme": "Smell"}, "first_seen", "date of the first review that mentions Smell"),
        ("anomalies", {}, {"anomaly": "buyer_burst"}, "reviews", "number of reviews one buyer wrote on 2026-03-01"),
        ("buyer_history", {}, {"review_id": "M1"}, "rating", "rating given in review M1"),
        ("buyer_history", {}, {"review_id": "M1"}, "date", "date of review M1"),
        ("check_pattern", {"theme": "Smell", "group": LOW_STARS}, None, "support", "number of 1–2 star reviews that mention Smell"),
        ("check_pattern", {"theme": "Smell", "group": LOW_STARS}, None, "share_in_group", "share of 1–2 star reviews that mention Smell"),
        ("check_pattern", {"theme": "Smell", "group": LOW_STARS}, None, "share_in_others",
         "share of the other reviews (not 1–2 star reviews) that mention Smell"),
        ("check_pattern", {"theme": "Smell", "group": LOW_STARS}, None, "lift",
         "how many times more common Smell is in 1–2 star reviews than in the other reviews"),
        ("check_pattern", {"theme": "Smell", "group": LOW_STARS}, None, "chance",
         "how likely it is that at least this many reviews mentioning Smell would be among 1–2 star reviews by chance"),
    ],
)
def test_number_meaning_is_exact_plain_words(tool, args, row, column, words):
    assert meaning(tool, args, row, column) == words


def test_busy_day_meaning():
    reviews = {f"S{i}": review(f"S{i}", "Boots", "", "2026-03-30" if i < 6 else "2026-01-01", 3) for i in range(7)}
    ctx = Context(themes=[], reviews_by_id=reviews)

    assert meaning("anomalies", {}, {"anomaly": "spike"}, "reviews", ctx) == "number of reviews written on 2026-03-30, an unusually busy day"


def test_every_column_of_every_tool_has_a_meaning_without_field_names():
    calls = {
        "theme_summary": {"theme": "Smell"},
        "crosstab": {"a": "theme", "b": "buyer_type"},
        "co_occurrence": {"theme": "Smell"},
        "keyword_search": {"keyword": "x"},
        "quotes_for_reviews": {"review_ids": ["M1"]},
        "compare_periods": {"period_a": MARCH_FIRST, "period_b": MARCH_LAST},
        "contrast_products": {"problem_theme": "Smell", "strength_theme": "Warmth"},
        "silent_reviews": {},
        "buyer_history": {},
        "rating_mismatch": {},
        "emerging_themes": {"window_days": 10},
        "anomalies": {},
        "check_pattern": {"theme": "Smell", "group": LOW_STARS},
    }
    assert set(calls) == set(TOOLS), "a new tool needs its meanings too"
    for tool, args in calls.items():
        table = TOOLS[tool](args, MEANING_CTX)
        assert table.rows, f"{tool}: the sample gives no row to check"
        for column in table.columns:
            row = dict(zip(table.columns, table.rows[0]))
            words = meaning(tool, args, row, column)
            assert words and "=" not in words and "_" not in words, (tool, column, words)


def test_stat_block_carries_its_meaning():
    block = {"type": "stat", "label": "Late delivery", "value": LATE_SHARE}

    assert render(block)["meaning"] == "share of reviews that mention Late delivery"


def test_pattern_only_seen_in_its_group_says_so():
    # Theme A (R09-R14) never appears outside the Jacket reviews.
    block = {"type": "pattern", "theme": "A", "group": {"kind": "product", "value": "Jacket", "start": None, "end": None},
             "text": "A only comes up for the jacket."}

    rendered = render(block, PIE_CTX)

    assert rendered["comparison"] == '"A" is only mentioned in Jacket reviews'


def test_rejected_pattern_message_shows_the_figures():
    # Comfort is in 25% of the late-delivery reviews and 25% of the others: no "x times more common" sentence.
    message = errors_of(pattern("Comfort"), PATTERN_CTX)

    assert "25% of reviews mentioning Late delivery vs 25% of other reviews" in message
    assert "more common in reviews" not in message


# --- rating impact on the cards ------------------------------------------------------------------------------


def test_cards_show_the_rating_impact_in_words_and_the_comparison():
    # Price: R1, R2, R5 rated 1, 2, 2 (average 1.67); the other reviews R3, R4 rated 5 and 4 (average 4.5): 2.8 lower.
    page = build_ledger([], CTX)

    price = page["ranking"]["problems"][0]
    assert price["impact_text"] == "its reviews are rated 2.8★ lower than the others"
    assert price["others_average"] == "4.5"
    comfort = page["ranking"]["strengths"][0]
    assert comfort["impact_text"] == "its reviews are rated 2.8★ higher than the others"


def test_problem_not_linked_to_lower_ratings_says_so():
    reviews = {f"R{i}": review(f"R{i}", "Jacket", "", "2026-03-02", 5 if i <= 3 else 2) for i in range(1, 7)}
    themes = [Theme("Tight but fine", "problem", tuple(obs(f"R{i}", "x") for i in range(1, 4)))]

    entry = build_ledger([], Context(themes=themes, reviews_by_id=reviews))["ranking"]["problems"][0]

    assert entry["impact_text"] == "mentioned, but not linked to lower ratings"


def test_cards_get_a_short_rating_impact_label():
    # The bubble shows "Impact on rating: -2.8★": the gap from stats.py, formatted by code, never by the page.
    ranking = build_ledger([], CTX)["ranking"]
    by_theme = {e["theme"]: e for e in ranking["problems"] + ranking["strengths"]}

    assert by_theme["Price"]["impact"] == "−2.8★"
    assert by_theme["Comfort"]["impact"] == "+2.8★"


def test_no_impact_label_when_not_linked_to_the_ratings():
    reviews = {f"R{i}": review(f"R{i}", "Jacket", "", "2026-03-02", 5 if i <= 3 else 2) for i in range(1, 7)}
    themes = [Theme("Tight but fine", "problem", tuple(obs(f"R{i}", "x") for i in range(1, 4)))]

    entry = build_ledger([], Context(themes=themes, reviews_by_id=reviews))["ranking"]["problems"][0]

    assert entry["impact"] == "", "an impact that rounds to nothing, or points the other way, is not shown as a number"


def test_small_files_get_a_note_that_impacts_are_rough():
    assert build_ledger([], CTX)["totals"]["impact_note"] == (
        "Based on fewer than 30 reviews: the rating impacts are rough estimates."
    )
    big = {f"R{i:02}": review(f"R{i:02}", "Jacket", "", "2026-03-02", 3) for i in range(30)}
    assert build_ledger([], Context(themes=[], reviews_by_id=big))["totals"]["impact_note"] == ""


# --- stat cards: the number once, in one sentence written by code ---------------------------------------------


@pytest.mark.parametrize(
    "column, sentence",
    [
        ("review_count", "2 reviews mention Late delivery"),
        ("share", "40% of reviews mention Late delivery"),
        ("average_rating", "Reviews that mention Late delivery average 1.5 stars"),
    ],
)
def test_stat_says_its_number_in_one_sentence(column, sentence):
    value = {"tool": "theme_summary", "args": {"theme": "Late delivery"}, "column": column}

    assert render({"type": "stat", "label": "Late delivery", "value": value})["sentence"] == sentence


def test_stat_sentence_for_a_single_review():
    ctx = Context(themes=[Theme("Smell", "problem", (obs("R1", "x"),))], reviews_by_id=REVIEWS)
    value = {"tool": "theme_summary", "args": {"theme": "Smell"}, "column": "review_count"}

    assert render({"type": "stat", "label": "Smell", "value": value}, ctx)["sentence"] == "1 review mentions Smell"


def test_stat_sentence_follows_a_cited_tool_result():
    ctx = Context(themes=THEMES, reviews_by_id=REVIEWS, calls={"t1": {"tool": "theme_summary", "args": {"theme": "Price"}}})
    block = {"type": "stat", "label": "Price", "value": {"ref": "t1", "column": "review_count"}}

    assert render(block, ctx)["sentence"] == "3 reviews mention Price"


def test_stat_sentence_for_other_numbers_gives_the_meaning_then_the_number():
    value = {"tool": "crosstab", "args": {"a": "theme", "b": "month"},
             "row": {"theme": "Price", "month": "2026-04"}, "column": "reviews"}

    assert render({"type": "stat", "label": "Price", "value": value})["sentence"] == (
        "Number of reviews written in 2026-04 that mention Price: 1"
    )


# --- star-rating charts: 5 stars down to 1, with zeros --------------------------------------------------------

JACKET_RATINGS = {"tool": "crosstab", "args": {"a": "rating", "b": "product", "where": {"product": "Jacket"}}}


@pytest.mark.parametrize("kind", ["bar_chart", "line_chart"])
def test_star_rating_chart_runs_from_five_to_one_and_shows_zeros(kind):
    chart = render({"type": kind, "title": "Jacket ratings", "source": JACKET_RATINGS, "x": "rating", "y": "reviews"})

    assert chart["series"] == [{"name": "reviews", "points": [["5", 0], ["4", 0], ["3", 0], ["2", 2], ["1", 1]]}]
    assert chart["labels"] == [["0", "0", "0", "2", "1"]]


def test_every_series_of_a_star_rating_chart_has_all_five_ratings():
    block = {"type": "bar_chart", "title": "Ratings", "source": {"tool": "crosstab", "args": {"a": "rating", "b": "product"}},
             "x": "rating", "y": "reviews", "series": "product"}

    chart = render(block)

    points = {s["name"]: s["points"] for s in chart["series"]}
    assert points["Boots"] == [["5", 1], ["4", 1], ["3", 0], ["2", 0], ["1", 0]]
    assert points["Jacket"] == [["5", 0], ["4", 0], ["3", 0], ["2", 2], ["1", 1]]


def test_star_ratings_as_series_run_from_five_to_one():
    block = {"type": "bar_chart", "title": "Ratings", "source": {"tool": "crosstab", "args": {"a": "product", "b": "rating"}},
             "x": "product", "y": "reviews", "series": "rating"}

    chart = render(block)

    assert [s["name"] for s in chart["series"]] == ["5★", "4★", "3★", "2★", "1★"]
    assert dict(chart["series"][2]) == {"name": "3★", "points": [["Jacket", 0], ["Boots", 0]]}


def test_chart_filtered_to_one_rating_does_not_show_the_others_as_zero():
    block = {"type": "bar_chart", "title": "Ratings", "x": "rating", "y": "reviews",
             "source": {"tool": "crosstab", "args": {"a": "rating", "b": "product", "where": {"rating": "2"}}}}

    assert render(block)["series"] == [{"name": "reviews", "points": [["2", 2]]}]


def test_rating_chart_from_another_tool_is_ordered_without_added_zeros():
    block = {"type": "bar_chart", "title": "Silent reviews", "source": {"tool": "silent_reviews"},
             "x": "rating", "y": "silent_reviews", "series": "product"}

    chart = render(block, Context(themes=[], reviews_by_id=REVIEWS))

    points = {s["name"]: s["points"] for s in chart["series"]}
    assert points == {"Boots": [["5", 1], ["4", 1]], "Jacket": [["2", 2], ["1", 1]]}


def test_rating_pie_shows_all_five_ratings_from_five_to_one():
    pie = render({"type": "pie_chart", "title": "Jacket ratings", "source": JACKET_RATINGS, "x": "rating", "y": "reviews"})

    assert [(s["label"], s["value"], s["share"]) for s in pie["slices"]] == [
        ("5", 0, "0%"), ("4", 0, "0%"), ("3", 0, "0%"), ("2", 2, "67%"), ("1", 1, "33%"),
    ]
    assert pie["total"] == 3


def test_rating_pie_with_a_rating_twice_is_sent_back():
    block = {"type": "pie_chart", "title": "Ratings", "source": {"tool": "crosstab", "args": {"a": "rating", "b": "product"}},
             "x": "rating", "y": "reviews"}

    assert "each rating once" in errors_of(block)


def test_rating_chart_with_a_rating_twice_is_sent_back():
    # Two products and no series: the page would show only one product's number for each rating.
    block = {"type": "bar_chart", "title": "Ratings", "source": {"tool": "crosstab", "args": {"a": "rating", "b": "product"}},
             "x": "rating", "y": "reviews"}

    assert "each rating once" in errors_of(block)


# --- charts: one value per label, so the page can never show just one of several ---------------------------------

# Jacket has reviews in two months, and April has reviews of two products.
BY_PRODUCT_AND_MONTH = {"tool": "crosstab", "args": {"a": "product", "b": "month"}}


@pytest.mark.parametrize("kind", ["bar_chart", "line_chart", "pie_chart"])
@pytest.mark.parametrize("x", ["product", "month"])
def test_chart_with_several_values_for_one_label_is_sent_back(kind, x):
    block = {"type": kind, "title": "Reviews", "source": BY_PRODUCT_AND_MONTH, "x": x, "y": "reviews"}

    assert f"each {x} once" in errors_of(block)


@pytest.mark.parametrize("kind", ["bar_chart", "line_chart"])
def test_series_that_does_not_separate_the_values_is_sent_back(kind):
    block = {"type": kind, "title": "Reviews", "source": BY_PRODUCT_AND_MONTH, "x": "product", "y": "reviews",
             "series": "product"}

    assert "each product once" in errors_of(block)


def test_chart_from_any_tool_is_checked_for_repeated_labels():
    # silent_reviews has one row per product and rating, so by product alone each product comes twice.
    block = {"type": "bar_chart", "title": "Silent reviews", "source": {"tool": "silent_reviews"},
             "x": "product", "y": "silent_reviews"}

    assert "each product once" in errors_of(block, Context(themes=[], reviews_by_id=REVIEWS))


@pytest.mark.parametrize("kind", ["bar_chart", "line_chart", "pie_chart"])
def test_chart_with_one_value_for_each_label_is_drawn(kind):
    source = {"tool": "crosstab", "args": {"a": "product", "b": "month", "where": {"product": "Jacket"}}}

    chart = render({"type": kind, "title": "Jacket reviews", "source": source, "x": "month", "y": "reviews"})

    shown = ([(s["label"], s["value"]) for s in chart["slices"]] if kind == "pie_chart"
             else [tuple(point) for point in chart["series"][0]["points"]])
    assert shown == [("2026-03", 2), ("2026-04", 1)]


def test_chart_still_wrong_after_the_redrafts_shows_a_notice_and_no_numbers():
    block = {"type": "bar_chart", "page": "issues", "title": "Reviews", "source": BY_PRODUCT_AND_MONTH,
             "x": "product", "y": "reviews"}

    [shown] = build_ledger([block], CTX)["report"]

    assert shown["type"] == "flagged_block" and "series" not in shown


# --- insights: one sentence and one chart or stat ---------------------------------------------------


PRICE_SHARE = {"tool": "theme_summary", "args": {"theme": "Price"}, "column": "share"}


def insight(**fields):
    return {"type": "insight", "text": "Price is the top complaint.", "review_ids": ["R1"], "visual": "stat",
            "value": PRICE_SHARE, **fields}


def test_insight_is_one_sentence_with_the_stat_that_shows_it():
    rendered = render(insight())

    assert rendered["type"] == "insight"
    assert rendered["text"] == "Price is the top complaint."
    assert rendered["review_ids"] == ["R1"]
    assert rendered["visual"]["type"] == "stat"
    assert rendered["visual"]["sentence"] == "60% of reviews mention Price"
    assert "title" not in rendered["visual"] and "label" not in rendered["visual"], "the sentence is the title"


def test_insight_with_a_chart():
    chart = {"source": {"tool": "crosstab", "args": {"a": "theme", "b": "product", "where": {"product": "Jacket"}}},
             "x": "theme", "y": "reviews"}

    rendered = render(insight(visual="bar_chart", value=None, **chart))

    assert rendered["visual"]["type"] == "bar_chart"
    assert rendered["visual"]["series"] == [{"name": "reviews", "points": [["Price", 3], ["Damaged box", 2], ["Late delivery", 2]]}]


def test_insight_longer_than_one_line_is_sent_back():
    sixteen = " ".join(["word"] * 16) + "."

    assert "at most 15 words" in errors_of(insight(text=sixteen))
    assert "one sentence" in errors_of(insight(text="Price leads. Delivery follows."))


def test_insight_needs_a_chart_or_stat():
    assert "'visual' must be one of" in errors_of(insight(visual=None))
    assert "'visual' must be one of" in errors_of(insight(visual="table"))


def test_insights_count_toward_the_page_cap():
    blocks = [insight(page="issues") for _ in range(7)]

    errors = check_blocks(blocks, CTX)

    assert len(errors) == 1 and "block 7" in errors[0] and "already has 6 insights" in errors[0]


# An insight's chart fits the screen: a bar chart has at most 6 bars.
MANY_REVIEWS = {f"R{n:02}": review(f"R{n:02}", "Jacket", "", f"2026-{n:02}-05", 1 + n % 5) for n in range(1, 11)}
MANY_THEMES = [Theme(f"T{i}", "problem", tuple(obs(f"R{n:02}", "x") for n in range(1, 2 + i))) for i in range(8)]
MANY_CTX = Context(themes=MANY_THEMES, reviews_by_id=MANY_REVIEWS)


def bars(x, b):
    return insight(text="Some topics stand out.", review_ids=["R01"], visual="bar_chart", value=None,
                   source={"tool": "crosstab", "args": {"a": x, "b": b, "where": {"product": "Jacket"}}}, x=x, y="reviews")


def test_insight_bar_chart_keeps_the_six_biggest_bars_and_says_so():
    visual = render(bars("theme", "product"), MANY_CTX)["visual"]

    assert [x for x, _ in visual["series"][0]["points"]] == ["T7", "T6", "T5", "T4", "T3", "T2"]
    assert visual["labels"] == [["8", "7", "6", "5", "4", "3"]]
    assert visual["cut"] == "Top 6 of 8"


def test_insight_bar_chart_that_fits_has_no_note():
    assert "cut" not in render(insight(visual="bar_chart", value=None, x="theme", y="reviews",
                                       source={"tool": "crosstab", "args": {"a": "theme", "b": "product", "where": {"product": "Jacket"}}}))["visual"]


def test_insight_bar_chart_by_month_with_too_many_bars_is_sent_back():
    assert "line_chart" in errors_of(bars("month", "product"), MANY_CTX)


# --- patterns: only the 6 strongest on the page -------------------------


def test_only_the_six_strongest_patterns_are_shown():
    weak = {**pattern("Price"), "page": None}
    strong = {**pattern("Damaged box"), "page": None}

    page = build_ledger([weak] + [strong] * 6, PATTERN_CTX)

    shown = [b for b in page["report"] if b["type"] == "pattern"]
    assert len(shown) == 6 and all(b["grade"] == "strong" for b in shown)
    assert len(page["patterns"]) == 6
    assert page["left_out"] == [{"type": "pattern", "page": "patterns", "reason": "only the 6 strongest patterns are shown"}]


def test_actions_are_numbered_one_two_three_in_the_order_shown():
    # The badge says the action's place in the list, not the rank of its theme (which can jump: 2, 3, 4, 10).
    blocks = [
        action(title="Fix delivery", themes=["Late delivery"], review_ids=["R1"]),
        action(title="Keep the comfort", text="Keep it.", themes=["Comfort"], review_ids=["R3"]),
        action(title="Review prices", text="Review them.", themes=["Price"], review_ids=["R1"]),
    ]

    actions = [b for b in build_ledger(blocks, CTX)["report"] if b["page"] == "actions"]

    assert [a["title"] for a in actions] == ["Review prices", "Fix delivery", "Keep the comfort"]
    assert [a["priority"] for a in actions] == [1, 2, 3]


# --- actions: a detailed recommendation and an optional chart or stat, shown when the action is clicked ----


def test_action_carries_a_detailed_recommendation_with_numbers_from_code():
    rendered = render(action(
        themes=["Price"], review_ids=["R1"],
        details="Compare prices with similar products; {share} of reviews mention price.",
        values={"share": PRICE_SHARE},
    ))

    assert rendered["details"] == "Compare prices with similar products; 60% of reviews mention price."


def test_action_details_are_kept_short_and_never_typed_numbers():
    long = " ".join(["word"] * 61) + "."

    assert "at most 60 words" in errors_of(action(details=long))
    assert "number typed directly" in errors_of(action(details="Cut prices by 10% now."))


def test_action_can_show_a_chart_or_stat_like_an_insight():
    rendered = render(action(themes=["Price"], review_ids=["R1"], visual="stat", value=PRICE_SHARE))

    assert rendered["visual"]["type"] == "stat"
    assert rendered["visual"]["sentence"] == "60% of reviews mention Price"


def test_action_without_details_or_visual_still_works():
    rendered = render(action())

    assert rendered["details"] == "" and rendered["visual"] is None
