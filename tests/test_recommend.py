# Tests for recommend.py, the report agent, with a fake model: these tests never call the real model.
import json
from datetime import date
from types import SimpleNamespace

from backend import llm
from backend.extract import Observation
from backend.loader import Review
from backend.recommend import INSTRUCTIONS, MAX_REDRAFTS, REPORT_SCHEMA, ToolSession, theme_index, write_report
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
    Theme("Comfort", "strength", (obs("R3", "Great boots", "strength"), obs("R4", "Comfortable", "strength"))),
    Theme("Price", "problem", (obs("R1", "too expensive"), obs("R2", "pricey"), obs("R5", "overpriced"))),
]


def block(kind, **fields):
    """A block as the model returns it: every field present, unused ones null. Blocks the agent places go on
    the issues page unless a test says otherwise; action and pattern blocks have fixed pages (null)."""
    names = ("text", "title", "label", "review_ids", "themes", "theme", "group", "source", "x", "y", "series", "value", "values")
    page = fields.get("page", None if kind in ("action", "pattern") else "issues")
    return {"type": kind, "page": page, **{name: fields.get(name) for name in names}}


def final(*blocks):
    text = json.dumps({"blocks": list(blocks)})
    return [SimpleNamespace(type="message", content=[SimpleNamespace(type="output_text", text=text)])]


def tool_call(name, args, call_id):
    return [SimpleNamespace(type="function_call", name=name, arguments=json.dumps(args), call_id=call_id)]


class FakeAgentModel:
    def __init__(self, *turns):
        self.responses = self
        self.calls = []
        self._turns = list(turns)

    def create(self, **kwargs):
        self.calls.append({**kwargs, "input": list(kwargs["input"])})
        return SimpleNamespace(output=self._turns.pop(0))


# --- theme index ------------------------------------------------------------------------------


def test_theme_index_is_ranked_with_counts_and_example_quotes_but_no_buyers():
    index = theme_index(THEMES, REVIEWS)

    assert "5 reviews" in index and "2026-03-02" in index and "2026-04-22" in index
    assert index.index("Problems") < index.index('1. "Price"') < index.index('2. "Late delivery"') < index.index("Strengths")
    assert '"Price": 3 reviews (60%), average rating 1.7' in index
    assert '"too expensive" (R1)' in index
    assert "B1" not in index and "B2" not in index, "buyer keys are not needed by the agent"


# --- tools ------------------------------------------------------------------------------------


def test_tool_results_get_ids_and_model_friendly_settings_are_converted():
    session = ToolSession(THEMES, REVIEWS)

    first = json.loads(session.handle("crosstab", {"a": "theme", "b": "product", "where": [{"dimension": "product", "value": "Jacket"}]}))
    second = json.loads(
        session.handle(
            "compare_periods",
            {"period_a": {"start": "2026-03-01", "end": "2026-03-31"}, "period_b": {"start": "2026-04-01", "end": "2026-04-30"}},
        )
    )

    assert first["result_id"] == "t1" and first["rows"][0] == ["Price", "Jacket", 3]
    assert second["result_id"] == "t2"
    assert session.calls["t1"] == {"tool": "crosstab", "args": {"a": "theme", "b": "product", "where": {"product": "Jacket"}}}


def test_tool_error_is_sent_back_and_gets_no_id():
    session = ToolSession(THEMES, REVIEWS)

    result = json.loads(session.handle("crosstab", {"a": "theme", "b": "colour", "where": None}))

    assert "colour" in result["error"]
    assert session.calls == {}


# --- whole report -----------------------------------------------------------------------------


def test_report_uses_tool_results_and_code_fills_every_number():
    model = FakeAgentModel(
        tool_call("crosstab", {"a": "theme", "b": "product", "where": None}, "c1"),
        final(
            block("heading", text="Where the problems are"),
            block("table", title="Themes by product", source="t1"),
            block(
                "text",
                text="Price complaints come from {price_jacket} Jacket reviews.",
                review_ids=["R1", "R2", "R5"],
                values=[{"name": "price_jacket", "source": "t1", "row": [{"column": "theme", "value": "Price"}, {"column": "product", "value": "Jacket"}], "column": "reviews"}],
            ),
        ),
    )

    page = write_report(THEMES, REVIEWS, client=model)

    assert [b["type"] for b in page["report"]] == ["heading", "table", "text"]
    assert page["report"][2]["text"] == "Price complaints come from 3 Jacket reviews."
    assert [p["theme"] for p in page["ranking"]["problems"]] == ["Price", "Late delivery"]
    assert all(call["model"] == llm.LARGE_MODEL for call in model.calls)
    assert any(
        isinstance(item, dict) and item.get("call_id") == "c1" and '"result_id": "t1"' in item["output"]
        for item in model.calls[1]["input"]
    )


def test_report_with_problems_is_sent_back_for_a_redraft():
    typed_number = block("text", text="About 60% of reviews mention price.", review_ids=["R1"])
    fixed = block(
        "text",
        text="About {price_share} of reviews mention price.",
        review_ids=["R1"],
        values=[{"name": "price_share", "source": "t1", "row": None, "column": "share"}],
    )
    model = FakeAgentModel(
        tool_call("theme_summary", {"theme": "Price"}, "c1"),
        final(typed_number),
        final(fixed),
    )

    page = write_report(THEMES, REVIEWS, client=model)

    feedback = model.calls[2]["input"][-1]
    assert feedback["role"] == "user" and "number typed directly" in feedback["content"]
    assert page["report"] == [
        {
            "type": "text",
            "text": "About 60% of reviews mention price.",
            "review_ids": ["R1"],
            "numbers": [{"value": "60%", "covers": "theme = Price", "meaning": "share of reviews that mention Price"}],
            "page": "issues",
        }
    ]


def test_block_still_wrong_after_the_redrafts_is_flagged():
    wrong = final(block("text", text="About 60% of reviews mention price.", review_ids=["R1"]))
    model = FakeAgentModel(*[wrong] * (1 + MAX_REDRAFTS))

    page = write_report(THEMES, REVIEWS, client=model)

    assert len(model.calls) == 1 + MAX_REDRAFTS == 3
    assert page["report"][0]["type"] == "flagged_block"


def test_no_themes_means_no_agent_call():
    model = FakeAgentModel()

    page = write_report([], REVIEWS, client=model)

    assert page["report"] == [] and model.calls == []


def test_agent_is_told_not_to_add_claims_the_reviews_do_not_show():
    # First real run: the agent called a theme "a conversion and repeat-purchase risk", which no review said.
    assert "Only write what the reviews and tool results show" in INSTRUCTIONS
    assert "possibility" in INSTRUCTIONS


def test_agent_is_told_to_declare_scope_and_say_it_in_the_sentence():
    assert "scope" in INSTRUCTIONS and "the sentence must say so" in INSTRUCTIONS


def test_scope_mismatch_is_sent_back_for_a_redraft():
    def count(scope):
        return [{"name": "n", "source": "t1", "row": [{"column": "theme", "value": "Price"}], "column": "reviews", "scope": scope}]

    model = FakeAgentModel(
        tool_call("crosstab", {"a": "theme", "b": "product", "where": [{"dimension": "product", "value": "Jacket"}]}, "c1"),
        final(block("text", text="Price has {n} reviews.", review_ids=["R1"], values=count([{"field": "theme", "value": "Price"}]))),
        final(block("text", text="Price has {n} Jacket reviews.", review_ids=["R1"],
                    values=count([{"field": "theme", "value": "Price"}, {"field": "product", "value": "Jacket"}]))),
    )

    page = write_report(THEMES, REVIEWS, client=model)

    assert "covers product = Jacket; theme = Price" in model.calls[2]["input"][-1]["content"]
    assert page["report"][0]["text"] == "Price has 3 Jacket reviews."


def test_agent_is_told_about_the_pages():
    for page in ("issues", "strengths", "patterns"):
        assert f'"{page}"' in INSTRUCTIONS


def test_page_label_passes_through_to_the_page_data():
    model = FakeAgentModel(final(block("heading", text="What customers love", page="strengths")))

    page = write_report(THEMES, REVIEWS, client=model)

    assert page["report"] == [{"type": "heading", "text": "What customers love", "page": "strengths"}]


def test_agent_is_told_about_patterns_and_correlation_wording():
    assert "- pattern:" in INSTRUCTIONS and "check_pattern" in INSTRUCTIONS
    assert "never" in INSTRUCTIONS and "causes" in INSTRUCTIONS
    assert "connection" not in INSTRUCTIONS


def test_agent_can_check_a_pattern_with_a_tool():
    session = ToolSession(THEMES, REVIEWS)

    result = json.loads(session.handle("check_pattern", {"theme": "Price", "group": {"kind": "product", "value": "Jacket", "start": None, "end": None}}))

    assert result["result_id"] == "t1"
    assert result["columns"][-1] == "grade"


def test_agent_is_told_actions_need_a_title_and_reviews_from_their_themes():
    assert "- action: title" in INSTRUCTIONS
    assert "from the themes it addresses" in INSTRUCTIONS


def test_agent_is_told_to_keep_the_ledger_short_and_use_pies():
    assert "at most 6 insights" in INSTRUCTIONS
    assert "pie_chart" in INSTRUCTIONS


def test_agent_is_told_a_chart_needs_one_value_for_each_label():
    assert "one value for each x value (in each series)" in INSTRUCTIONS
    assert "filter it to one value with where" in INSTRUCTIONS


def test_theme_index_is_ranked_by_rating_impact_and_shows_it():
    index = theme_index(THEMES, REVIEWS)

    assert "ranked by rating impact" in index
    assert "its reviews are rated 2.8★ lower than the others" in index  # Price


def test_agent_writes_insights_one_sentence_and_one_visual():
    assert "- insight:" in INSTRUCTIONS
    assert "one sentence of at most 15 words" in INSTRUCTIONS
    assert "visual" in INSTRUCTIONS
    item = REPORT_SCHEMA["properties"]["blocks"]["items"]
    assert "insight" in item["properties"]["type"]["enum"]
    assert item["properties"]["visual"] == {"anyOf": [{"type": "string", "enum": ["bar_chart", "line_chart", "pie_chart", "stat"]}, {"type": "null"}]}


def test_agent_writes_insights_and_patterns_as_punchy_takeaways_without_causes():
    assert "takeaway" in INSTRUCTIONS
    assert "Comfort is the clearest sign of a happy review" in INSTRUCTIONS
    assert "never a cause" in INSTRUCTIONS
    assert "professional" in INSTRUCTIONS and "no slang" in INSTRUCTIONS


def test_agent_words_actions_constructively_without_implying_bad_faith():
    assert "constructive" in INSTRUCTIONS
    assert "never imply" in INSTRUCTIONS and "dishonest" in INSTRUCTIONS


def test_agent_can_give_actions_details_and_a_visual():
    assert "details" in INSTRUCTIONS
    item = REPORT_SCHEMA["properties"]["blocks"]["items"]
    assert item["properties"]["details"] == {"type": ["string", "null"]}
