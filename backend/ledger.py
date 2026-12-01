# Builds the ledger page data from the report agent's building blocks (NOTES.md, "building blocks").
# Checks every block, runs the stats.py tool calls behind numbers, charts and tables, fills placeholders,
# and always adds the full ranking and the flagged items. Pure code: no model calls.
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from backend import stats
from backend.extract import COUNTED_STATUSES, Observation
from backend.loader import Review
from backend.themes import Theme

# PROVISIONAL (NOTES.md): a ledger is read at a glance.
MAX_INSIGHT_WORDS = 40  # per text or highlight block: one or two sentences
MAX_INSIGHTS_PER_PAGE = 6  # insight blocks per page (headings and pattern cards do not count)
MAX_TABLE_ROWS = 8  # bigger tables go back to the agent: filter them or use a chart
PIE_SLICES = 4  # a pie shows the top 4 and adds up the rest as "Other"
INSIGHT_TYPES = ("insight", "text", "highlight", "stat", "quotes", "table", "bar_chart", "line_chart", "pie_chart")
ONE_LINER_WORDS = 15  # PROVISIONAL (NOTES.md): an insight is one sentence of at most this many words
VISUALS = ("bar_chart", "line_chart", "pie_chart", "stat")  # what an insight shows under its sentence
MAX_PATTERNS = 6  # PROVISIONAL (NOTES.md): pattern cards on the page, strongest first
INSIGHT_MAX_BARS = 6  # PROVISIONAL (NOTES.md): an insight's bar chart fits the screen without scrolling
PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


class BlockError(Exception):
    """A problem with one block, worded so the agent can fix it."""


@dataclass(frozen=True)
class Context:
    themes: Sequence[Theme]
    reviews_by_id: Mapping[str, Review]
    flagged: Sequence[Observation] = ()  # flagged items that are in no theme (e.g. quotes that never matched)
    # Tool calls the report agent made in this run, by result id ("t1": {"tool": ..., "args": {...}}).
    # A source {"ref": "t1"} can only cite one of these, so every claim rests on a tool the agent really called.
    calls: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)

    def names_with_digits(self) -> list[str]:
        """Theme and product names that contain digits ("iPhone 15"); digits inside them are not typed numbers."""
        names = {theme.name for theme in self.themes} | {review.product for review in self.reviews_by_id.values()}
        return sorted((name for name in names if any(c.isdigit() for c in name)), key=len, reverse=True)


# --- Tools the agent can name as a source -------------------------------------------------------


def _period(value: Any) -> tuple[date, date]:
    start, end = value
    return date.fromisoformat(start), date.fromisoformat(end)


TOOLS: dict[str, Callable[[Mapping[str, Any], Context], stats.Table]] = {
    "theme_summary": lambda a, c: stats.theme_summary(a["theme"], c.themes, c.reviews_by_id),
    "crosstab": lambda a, c: stats.crosstab(a["a"], a["b"], c.themes, c.reviews_by_id, a.get("where")),
    "co_occurrence": lambda a, c: stats.co_occurrence(a["theme"], c.themes),
    "keyword_search": lambda a, c: stats.keyword_search(a["keyword"], c.reviews_by_id),
    "quotes_for_reviews": lambda a, c: stats.quotes_for_reviews(a["review_ids"], c.themes),
    "compare_periods": lambda a, c: stats.compare_periods(
        _period(a["period_a"]), _period(a["period_b"]), c.themes, c.reviews_by_id
    ),
    "contrast_products": lambda a, c: stats.contrast_products(
        a["problem_theme"], a["strength_theme"], c.themes, c.reviews_by_id
    ),
    "silent_reviews": lambda a, c: stats.silent_reviews(c.themes, c.reviews_by_id),
    "buyer_history": lambda a, c: stats.buyer_history(c.themes, c.reviews_by_id, a.get("buyer")),
    "rating_mismatch": lambda a, c: stats.rating_mismatch(c.themes, c.reviews_by_id),
    "emerging_themes": lambda a, c: stats.emerging_themes(
        c.themes, c.reviews_by_id, window_days=a.get("window_days"), window_share=a.get("window_share")
    ),
    "anomalies": lambda a, c: stats.anomalies(c.reviews_by_id),
    "check_pattern": lambda a, c: stats.check_pattern(a["theme"], a["group"], c.themes, c.reviews_by_id),
}


def _call_of(source: Mapping[str, Any], ctx: Context) -> Mapping[str, Any]:
    """The tool call behind a source that run_tool has accepted: the source itself, or the call its "ref" cites."""
    return ctx.calls[source["ref"]] if isinstance(source.get("ref"), str) else source


def run_tool(call: Any, ctx: Context) -> stats.Table:
    if isinstance(call, Mapping) and isinstance(call.get("ref"), str):
        if call["ref"] not in ctx.calls:
            raise BlockError(f"no tool result {call['ref']!r} in this run; cite the result_id of a tool you called")
        call = ctx.calls[call["ref"]]
    if not isinstance(call, Mapping) or not isinstance(call.get("tool"), str):
        raise BlockError('a source must look like {"ref": "<result_id>"} or {"tool": "<name>", "args": {...}}')
    name, args = call["tool"], call.get("args", {})
    if name not in TOOLS:
        raise BlockError(f"unknown tool {name!r}; use one of: {', '.join(TOOLS)}")
    if not isinstance(args, Mapping):
        raise BlockError(f"{name}: args must be an object")
    try:
        return TOOLS[name](args, ctx)
    except KeyError as error:
        raise BlockError(f"{name}: missing setting {error.args[0]!r}") from None
    except (ValueError, TypeError) as error:
        raise BlockError(f"{name}: {error}") from None


# --- Numbers: picked from a tool result and formatted by code ------------------------------------


def format_value(column: str, value: Any) -> str:
    if column == "change":  # difference between two shares: percentage points, not percent
        return f"{value * 100:+.0f} points"
    if column == "share" or column.startswith("share_"):  # not "shared_reviews", which is a count
        return f"{value * 100:.0f}%"
    if column == "average_rating":
        return f"{value:.1f}"
    if column == "lift":  # how many times more common in a group than in the other reviews
        return "only seen in this group" if value is None or value == float("inf") else f"{value:.1f}×"
    if column == "chance":  # how easily a pattern could be a coincidence
        return f"{value * 100:.1f}%"
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)


def scope_of(call: Mapping[str, Any], selector: Mapping[str, Any]) -> list[tuple[str, str]]:
    """What a number covers: every setting of the tool call it came from (except a and b, which only choose the
    table's columns) and the row picked. E.g. [("product", "Jacket"), ("theme", "Late delivery")]."""
    pairs: list[tuple[str, str]] = []
    for key, value in (call.get("args") or {}).items():
        if key in ("a", "b") or value is None:
            continue
        if key == "where":
            pairs += [(dimension, str(item)) for dimension, item in value.items()]
        elif key in ("period_a", "period_b"):
            pairs.append((key, f"{value[0]} to {value[1]}"))
        elif isinstance(value, list):
            pairs.append((key, ", ".join(map(str, value))))
        else:
            pairs.append((key, str(value)))
    return pairs + [(key, str(value)) for key, value in selector.items()]


def _describe(scope: list[tuple[str, str]]) -> str:
    return "; ".join(f"{field} = {value}" for field, value in scope) or "all reviews"


def _check_declared_scope(declared: Any, actual: list[tuple[str, str]], source: str) -> None:
    """The agent's declared scope must match what the number really covers (any order, any case)."""

    def normalized(pairs: Iterable[tuple[str, str]]) -> Counter:
        return Counter((" ".join(f.split()).casefold(), " ".join(v.split()).casefold()) for f, v in pairs)

    try:
        pairs = [(item["field"], item["value"]) for item in declared]
    except (TypeError, KeyError):
        raise BlockError(f'{source}: "scope" must be a list of {{"field", "value"}}') from None
    if normalized(pairs) != normalized(actual):
        raise BlockError(
            f"{source}: this number covers {_describe(actual)}; your scope says {_describe(pairs)}. "
            "Set the scope to match, and make the sentence say what the number covers."
        )


def _reviews_phrase(filters: Iterable[tuple[str, Any]]) -> str:
    """The reviews picked out by (dimension, value) pairs, e.g. "Jacket reviews rated 1 that mention Late delivery"."""
    picked: dict[str, list[str]] = {}
    for dimension, value in filters:
        values = picked.setdefault(dimension, [])
        if str(value) not in values:
            values.append(str(value))
    phrase = "reviews"
    for product in picked.get("product", []):
        phrase = "reviews with no product named" if product == "(unknown)" else f"{product} reviews"
    for rating in picked.get("rating", []):
        phrase += f" rated {rating}"
    for month in picked.get("month", []):
        phrase += f" written in {month}"
    for buyer_type in picked.get("buyer_type", []):
        phrase += " with no buyer named" if buyer_type == "unknown" else f" by {buyer_type} buyers"
    if picked.get("theme"):
        phrase += f" that mention {' and '.join(picked['theme'])}"
    return phrase


def _meanings(tool: str, args: Mapping[str, Any], row: Mapping[str, Any]) -> dict[str, str]:
    """For one row of a tool's table: what each column's value is, in plain words. "row" describes the row itself,
    for columns with no entry of their own (names, ids and the like)."""
    theme = row.get("theme")
    match tool:
        case "theme_summary":
            return {
                "review_count": f"number of reviews that mention {theme}",
                "share": f"share of reviews that mention {theme}",
                "average_rating": f"average rating of reviews that mention {theme}",
                "row": f"the summary of {theme}",
            }
        case "crosstab":
            a, b = args["a"], args["b"]
            reviews = _reviews_phrase([(a, row[a]), (b, row[b]), *(args.get("where") or {}).items()])
            return {"reviews": f"number of {reviews}", "row": f"the count of {reviews}"}
        case "co_occurrence":
            first = args["theme"]
            return {
                "shared_reviews": f"number of reviews that mention both {first} and {theme}",
                "share": f"share of reviews mentioning {first} that also mention {theme}",
                "row": f"the themes found in the same reviews as {first}",
            }
        case "keyword_search":
            return {"row": f"a search for reviews that use the words “{args['keyword']}”"}
        case "quotes_for_reviews":
            return {
                "quote": f"words from review {row['review_id']} about {theme}",
                "row": f"a quote from review {row['review_id']} about {theme}",
            }
        case "compare_periods":
            (start_a, end_a), (start_b, end_b) = args["period_a"], args["period_b"]
            first, second = f"reviews from {start_a} to {end_a}", f"reviews from {start_b} to {end_b}"
            return {
                "reviews_a": f"number of {first} that mention {theme}",
                "share_a": f"share of {first} that mention {theme}",
                "reviews_b": f"number of {second} that mention {theme}",
                "share_b": f"share of {second} that mention {theme}",
                "change": f"change in the share of reviews that mention {theme} between two periods: "
                f"{start_a} to {end_a}, then {start_b} to {end_b}",
                "row": f"the comparison of two periods for {theme}",
            }
        case "contrast_products":
            reviews = _reviews_phrase([("product", row["product"])])
            return {
                "problem_reviews": f"number of {reviews} that mention {args['problem_theme']}",
                "strength_reviews": f"number of {reviews} that mention {args['strength_theme']}",
                "row": f"the comparison for {reviews}",
            }
        case "silent_reviews":
            reviews = _reviews_phrase([("product", row["product"]), ("rating", row["rating"])])
            return {
                "silent_reviews": f"number of {reviews} with no problem or strength mentioned",
                "reviews": f"number of {reviews}",
                "share": f"share of {reviews} with no problem or strength mentioned",
                "row": f"the count of {reviews}",
            }
        case "buyer_history":
            review = f"review {row['review_id']}"
            return {"rating": f"rating given in {review}", "date": f"date of {review}", "row": f"the buyer history for {review}"}
        case "rating_mismatch":
            unusual = stats.HIGH_RATINGS if row["kind"] == "problem" else stats.LOW_RATINGS
            rated = f"rated {' or '.join(map(str, unusual))}"
            return {
                "mismatched_reviews": f"number of reviews {rated} that mention {theme}",
                "theme_reviews": f"number of reviews that mention {theme}",
                "share": f"share of reviews mentioning {theme} that are {rated}",
                "row": f"the ratings that do not match {theme}",
            }
        case "emerging_themes":
            if args.get("window_days") is not None:
                window = f"the last {args['window_days']} days up to the newest review"
            else:
                window = f"the last {args['window_share'] * 100:g}% of the time the reviews cover"
            return {
                "recent_reviews": f"number of reviews that mention {theme} in {window}",
                "previous_reviews": f"number of reviews that mention {theme} in the period of the same length just before {window}",
                "first_seen": f"date of the first review that mentions {theme}",
                "row": f"the growth of {theme}",
            }
        case "anomalies":
            day = row["date"]
            if row["anomaly"] == "spike":
                count = f"number of reviews written on {day}, an unusually busy day"
            else:
                count = f"number of reviews one buyer wrote on {day}"
            return {"reviews": count, "row": f"the unusual activity on {day}"}
        case "check_pattern":
            group = row["group"]
            return {
                "support": f"number of {group} that mention {theme}",
                "share_in_group": f"share of {group} that mention {theme}",
                "share_in_others": f"share of the other reviews (not {group}) that mention {theme}",
                "lift": f"how many times more common {theme} is in {group} than in the other reviews",
                "chance": f"how likely it is that at least this many reviews mentioning {theme} would be among {group} by chance",
                "row": f"the check of {theme} in {group}",
            }
    return {"row": "the report's figures"}


def _meaning(call: Mapping[str, Any], column: str, row: Mapping[str, Any]) -> str:
    """What a value shown to the manager is, e.g. "share of reviews that mention Late delivery". Worked out by code
    from the tool, the column and the row it came from, so it cannot differ from what was computed."""
    words = _meanings(call["tool"], call.get("args") or {}, row)
    return words.get(column) or f"{column.replace('_', ' ')} from {words['row']}"


def resolve_value(ref: Any, ctx: Context) -> tuple[str, str, str]:
    """{"ref" (or "tool" and "args"), "row": {column: value}, "column", optional "scope"} -> (the formatted value,
    what it covers, what it means in plain words). "row" may be left out when the tool returns a single row. A
    declared scope must match."""
    table = run_tool(ref, ctx)
    source = ref.get("ref") or ref.get("tool")
    column = ref.get("column")
    if column not in table.columns:
        raise BlockError(f"{source}: no column {column!r}; columns are {', '.join(table.columns)}")
    selector = ref.get("row") or {}
    if not isinstance(selector, Mapping):
        raise BlockError(f'{source}: "row" must be an object like {{"theme": "Late delivery"}}')
    for key in selector:
        if key not in table.columns:
            raise BlockError(f"{source}: no column {key!r} to pick a row by")
    matches = [
        row
        for row in table.rows
        if all(str(row[table.columns.index(key)]) == str(value) for key, value in selector.items())
    ]
    if len(matches) != 1:
        raise BlockError(
            f"{source}: {len(matches)} rows match {dict(selector)}; pick exactly one with \"row\" "
            f"(the first {len(table.rows)} of {table.total_rows} rows are available)"
        )
    call = _call_of(ref, ctx)
    scope = scope_of(call, selector)
    if ref.get("scope") is not None:
        _check_declared_scope(ref["scope"], scope, source)
    row = dict(zip(table.columns, matches[0]))
    return format_value(column, row[column]), _describe(scope), _meaning(call, column, row)


# --- Field checks ----------------------------------------------------------------------------------


def _text_field(block: Mapping, name: str) -> str:
    value = block.get(name)
    if not isinstance(value, str) or not value.strip():
        raise BlockError(f"{name!r} must be non-empty text")
    return value


def _list_field(block: Mapping, name: str) -> list[str]:
    value = block.get(name)
    if not isinstance(value, list) or not value or not all(isinstance(item, str) for item in value):
        raise BlockError(f"{name!r} must be a non-empty list of text")
    return value


def _typed_number(text: str, ctx: Context) -> bool:
    text = PLACEHOLDER.sub("", text)
    for name in ctx.names_with_digits():
        text = re.sub(re.escape(name), "", text, flags=re.IGNORECASE)
    return re.search(r"\d", text) is not None


def _plain(block: Mapping, name: str, ctx: Context, errors: list[str]) -> str:
    """Text without placeholders (headings, titles, labels): no numbers at all."""
    text = _text_field(block, name)
    if _typed_number(text, ctx):
        errors.append(f"{name!r} contains a number typed directly; numbers come from stat, chart and table blocks")
    return text


def _filled(block: Mapping, ctx: Context, errors: list[str]) -> tuple[str, list[dict[str, str]]]:
    """The block's "text" with every {placeholder} replaced by a value computed from its source in "values",
    and the numbers it holds, each with what it covers and what it means (shown to the manager next to the text)."""
    text = _text_field(block, "text")
    values = block.get("values", {})
    if not isinstance(values, Mapping):
        raise BlockError('"values" must be an object: placeholder name -> source')
    if _typed_number(text, ctx):
        errors.append(
            "'text' contains a number typed directly; write a placeholder such as {late_share} "
            'and give its source in "values"'
        )
    filled = {}
    for name in dict.fromkeys(PLACEHOLDER.findall(text)):
        if name not in values:
            errors.append(f'placeholder {{{name}}} has no source in "values"')
            continue
        try:
            filled[name] = resolve_value(values[name], ctx)
        except BlockError as error:
            errors.append(f"placeholder {{{name}}}: {error}")
    numbers = [{"value": value, "covers": covers, "meaning": meaning} for value, covers, meaning in filled.values()]
    return PLACEHOLDER.sub(lambda match: filled.get(match.group(1), (match.group(0),))[0], text), numbers


def _review_ids(block: Mapping, ctx: Context, errors: list[str]) -> list[str]:
    review_ids = _list_field(block, "review_ids")
    unknown = [review_id for review_id in review_ids if review_id not in ctx.reviews_by_id]
    if unknown:
        errors.append(f"unknown review id(s): {', '.join(unknown)}")
    return review_ids


def _themes_by_name(ctx: Context) -> dict[str, Theme]:
    return {theme.name: theme for theme in ctx.themes}


def _theme_names(block: Mapping, ctx: Context, errors: list[str]) -> list[str]:
    names = _list_field(block, "themes")
    unknown = [name for name in names if name not in _themes_by_name(ctx)]
    if unknown:
        errors.append(f"unknown theme(s): {', '.join(unknown)}")
    return names


def _counted_ids(theme: Theme) -> set[str]:
    return {o.review_id for o in theme.observations if o.status in COUNTED_STATUSES}


# --- One renderer per block type ---------------------------------------------------------------------


def _heading(block: Mapping, ctx: Context, errors: list[str]) -> dict:
    return {"type": "heading", "text": _plain(block, "text", ctx, errors)}


def _paragraph(block: Mapping, ctx: Context, errors: list[str]) -> dict:  # text and highlight
    text, numbers = _filled(block, ctx, errors)
    if len(text.split()) > MAX_INSIGHT_WORDS:
        errors.append(
            f"'text' is too long ({len(text.split())} words); write at most {MAX_INSIGHT_WORDS} words, one or two sentences"
        )
    return {"type": block["type"], "text": text, "review_ids": _review_ids(block, ctx, errors), "numbers": numbers}


def _stat_sentence(call: Mapping[str, Any], column: str, value: str, meaning: str) -> str:
    """The stat card's one line: the number once, in a sentence written by code from the calculation."""
    if call["tool"] == "theme_summary":
        theme = call["args"]["theme"]
        if column == "review_count":
            return f"{value} review mentions {theme}" if value == "1" else f"{value} reviews mention {theme}"
        if column == "share":
            return f"{value} of reviews mention {theme}"
        if column == "average_rating":
            return f"Reviews that mention {theme} average {value} stars"
    return f"{meaning[0].upper()}{meaning[1:]}: {value}"


def _stat(block: Mapping, ctx: Context, errors: list[str]) -> dict:
    label = _plain(block, "label", ctx, errors)
    if "value" not in block:
        raise BlockError('"value" is missing: give a source with "tool", "args", "row" and "column"')
    source = block["value"]
    value, covers, meaning = resolve_value(source, ctx)
    sentence = _stat_sentence(_call_of(source, ctx), source["column"], value, meaning)
    return {"type": "stat", "label": label, "value": value, "covers": covers, "meaning": meaning, "sentence": sentence}


def _quotes(block: Mapping, ctx: Context, errors: list[str]) -> dict:
    quotes = [
        {"review_id": review_id, "theme": theme.name, "quote": o.quote, "resolved_by_vote": o.status == "resolved_by_vote"}
        for review_id in _review_ids(block, ctx, errors)
        for theme in ctx.themes
        for o in theme.observations
        if o.review_id == review_id and o.status in COUNTED_STATUSES
    ]
    if not quotes and not errors:
        errors.append("none of these reviews has a counted quote")
    return {"type": "quotes", "quotes": quotes[: stats.MAX_QUOTES]}


def _table(block: Mapping, ctx: Context, errors: list[str]) -> dict:
    title = _plain(block, "title", ctx, errors)
    table = run_tool(block.get("source"), ctx)
    if table.total_rows > MAX_TABLE_ROWS:
        raise BlockError(
            f"a table may have at most {MAX_TABLE_ROWS} rows (this one has {table.total_rows}); filter it (e.g. with "
            "where), or show it as a bar chart or pie chart"
        )
    return {
        "type": "table",
        "title": title,
        "columns": list(table.columns),
        "rows": [[format_value(column, value) for column, value in zip(table.columns, row)] for row in table.rows],
        "total_rows": table.total_rows,
    }


def _star_ratings(source: Mapping[str, Any], table: stats.Table, ctx: Context) -> stats.Table:
    """The table for a chart by star rating: a crosstab gets every rating from 5 to 1, zeros included. Other tools'
    tables are left as they are: in them a missing row does not mean zero."""
    call = _call_of(source, ctx)
    if call["tool"] != "crosstab":
        return table
    return stats.fill_star_ratings(table, call["args"].get("where"))


def _highest_first(rating: Any) -> int:
    return -int(rating)


def _each_label_once(x: str, labels: Sequence[Any]) -> None:
    """The page shows one value for each label, so a label with several values would show only one of them (or repeat
    a pie slice). Code does not add them up either: a review can mention several themes, so a sum could count it
    twice. The chart goes back to the agent."""
    if len(set(labels)) < len(labels):
        raise BlockError(
            f"the chart needs each {x.replace('_', ' ')} once, but some have several values; filter the other column "
            "to one value with where, or set it as the series of a bar or line chart"
        )


def _chart(block: Mapping, ctx: Context, errors: list[str]) -> dict:  # bar_chart and line_chart
    title = _plain(block, "title", ctx, errors)
    table = run_tool(block.get("source"), ctx)
    x, y, series = block.get("x"), block.get("y"), block.get("series")
    for name, column in [("x", x), ("y", y)] + ([("series", series)] if series is not None else []):
        if column not in table.columns:
            raise BlockError(f"{name!r}: no column {column!r}; columns are {', '.join(table.columns)}")
    if not table.rows:
        raise BlockError("the source returned no rows; there is nothing to draw")
    if table.total_rows > len(table.rows):
        # A chart drawn from a cut table would silently leave data out.
        raise BlockError(
            f"the source has {table.total_rows} rows but only the first {len(table.rows)} of {table.total_rows} rows "
            "are available, so the chart would leave data out; filter it (e.g. with where) or use a table"
        )
    x_at, y_at = table.columns.index(x), table.columns.index(y)
    if not all(isinstance(row[y_at], (int, float)) and not isinstance(row[y_at], bool) for row in table.rows):
        raise BlockError(f"'y': column {y!r} is not a number")
    if "rating" in (x, series):
        table = _star_ratings(block["source"], table, ctx)
    groups: dict[str, list] = {}
    for row in table.rows:
        name = str(row[table.columns.index(series)]) if series is not None else y
        groups.setdefault(name, []).append([row[x_at], row[y_at]])
    for points in groups.values():
        _each_label_once(x, [point[0] for point in points])
    if block["type"] == "line_chart":
        if x == "month":
            _fill_empty_months(groups)
        for points in groups.values():
            points.sort(key=lambda point: str(point[0]))
    if x == "rating":  # star ratings run from 5 down to 1
        for points in groups.values():
            points.sort(key=lambda point: _highest_first(point[0]))
    names = sorted(groups, key=_highest_first) if series == "rating" else sorted(groups)
    shown = {name: f"{name}★" if series == "rating" else name for name in names}
    return {
        "type": block["type"],
        "title": title,
        "x": x,
        "y": y,
        "y_unit": _unit(y),
        "series": [{"name": shown[name], "points": groups[name]} for name in names],
        # Ready-to-show text for every value, in the same order as each series' points: the page never calculates.
        "labels": [[format_value(y, point[1]) for point in groups[name]] for name in names],
        "total_rows": table.total_rows,
    }


def _unit(column: str) -> str:
    """How the page shows a chart's values: "percent" for shares, "points" for changes between shares, else "number"."""
    if column == "change":
        return "points"
    if column == "share" or column.startswith("share_"):
        return "percent"
    return "number"


def _fill_empty_months(groups: dict[str, list]) -> None:
    """Tools list only months that have reviews; a line chart must show the months in between as 0, not skip them."""
    months = [point[0] for points in groups.values() for point in points]
    first, last = min(months), max(months)
    year, month = int(first[:4]), int(first[5:7])
    every_month = []
    while f"{year:04}-{month:02}" <= last:
        every_month.append(f"{year:04}-{month:02}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    for points in groups.values():
        present = {point[0] for point in points}
        points.extend([m, 0] for m in every_month if m not in present)


def _pie(block: Mapping, ctx: Context, errors: list[str]) -> dict:
    """Shares of a whole: the top PIE_SLICES rows of a tool result and the rest added up as "Other", all by code."""
    title = _plain(block, "title", ctx, errors)
    table = run_tool(block.get("source"), ctx)
    x, y = block.get("x"), block.get("y")
    for name, column in (("x", x), ("y", y)):
        if column not in table.columns:
            raise BlockError(f"{name!r}: no column {column!r}; columns are {', '.join(table.columns)}")
    if table.total_rows > len(table.rows):
        raise BlockError(
            f"the source has {table.total_rows} rows but only the first {len(table.rows)} are available, so \"Other\" "
            "would be wrong; filter it (e.g. with where)"
        )
    x_at, y_at = table.columns.index(x), table.columns.index(y)
    if _unit(y) != "number" or not all(isinstance(r[y_at], int) and not isinstance(r[y_at], bool) and r[y_at] >= 0 for r in table.rows):
        raise BlockError(f"'y': a pie needs counts (whole numbers such as reviews), not {y!r}")
    if x == "rating":
        table = _star_ratings(block["source"], table, ctx)
    values = [(str(r[x_at]), r[y_at]) for r in table.rows]
    _each_label_once(x, [label for label, _ in values])
    if x == "rating":
        # Star ratings: all of them, from 5 down to 1, zeros included, so there is no "Other".
        slices = sorted(values, key=lambda row: _highest_first(row[0]))
    else:
        rows = sorted((row for row in values if row[1] > 0), key=lambda row: (-row[1], row[0]))
        top, rest = rows[:PIE_SLICES], rows[PIE_SLICES:]
        slices = top + ([("Other", sum(value for _, value in rest))] if rest else [])
    total = sum(value for _, value in slices)
    if not total:
        raise BlockError("the source has nothing to show: every count is 0")
    caption = (
        "Each slice is a share of all mentions: one review can mention several themes."
        if x == "theme"
        else f"Each slice is a share of the total ({total} {y.replace('_', ' ')})."
    )
    return {
        "type": "pie_chart",
        "title": title,
        "x": x,
        "y": y,
        "slices": [{"label": label, "value": value, "share": format_value("share", value / total)} for label, value in slices],
        "total": total,
        "caption": caption,
    }


def _insight(block: Mapping, ctx: Context, errors: list[str]) -> dict:
    """One sentence and the one chart or stat that shows it. The sentence is the visual's title, so the visual
    has none; the reviews behind it are opened by clicking, not shown."""
    text, numbers = _filled(block, ctx, errors)
    words = len(text.split())
    if words > ONE_LINER_WORDS:
        errors.append(f"'text' is too long ({words} words); an insight is one sentence of at most {ONE_LINER_WORDS} words")
    if re.search(r"[.!?]\s+\S", text):
        errors.append("'text' has more than one sentence; an insight is one sentence")
    review_ids = _review_ids(block, ctx, errors)
    return {"type": "insight", "text": text, "numbers": numbers, "review_ids": review_ids, "visual": _visual(block, ctx, errors)}


def _visual(block: Mapping, ctx: Context, errors: list[str]) -> dict:
    """The one chart or stat of an insight (or an action): checked as a chart or stat block; its title and label are
    not shown, because the sentence above it is the title."""
    visual = block.get("visual")
    if visual not in VISUALS:
        raise BlockError(f"'visual' must be one of: {', '.join(VISUALS)} (the chart or stat that shows the sentence)")
    shown = RENDERERS[visual]({**block, "type": visual, "title": "insight", "label": "insight"}, ctx, errors)
    shown = {key: value for key, value in shown.items() if key not in ("title", "label")}
    if visual == "bar_chart":
        shown = _biggest_bars(shown, block.get("x"))
    return shown


def _biggest_bars(chart: dict, x: Any) -> dict:
    """An insight's bar chart keeps its INSIGHT_MAX_BARS biggest bars (in the tool's order) and says it was cut.
    A timeline cannot drop months, so a bar chart by month with more bars is sent back as a line chart."""
    xs = list(dict.fromkeys(point[0] for series in chart["series"] for point in series["points"]))
    if len(xs) <= INSIGHT_MAX_BARS:
        return chart
    if x == "month":
        raise BlockError(
            f"an insight's bar chart has at most {INSIGHT_MAX_BARS} bars and this one has {len(xs)} months; "
            "use a line_chart for a timeline"
        )
    totals = {value: sum(p[1] for s in chart["series"] for p in s["points"] if p[0] == value) for value in xs}
    keep = set(sorted(xs, key=lambda value: -totals[value])[:INSIGHT_MAX_BARS])  # ties keep the tool's order
    series, labels = [], []
    for s, texts in zip(chart["series"], chart["labels"]):
        kept = [(point, text) for point, text in zip(s["points"], texts) if point[0] in keep]
        series.append({**s, "points": [point for point, _ in kept]})
        labels.append([text for _, text in kept])
    return {**chart, "series": series, "labels": labels, "cut": f"Top {INSIGHT_MAX_BARS} of {len(xs)}"}


PATTERN_QUOTES = 2  # checked quotes code attaches to each pattern


def _comparison(p: stats.PatternStats) -> str:
    """The pattern in one statement a manager can read without comparing numbers."""
    if p.lift == float("inf"):
        return f'"{p.theme}" is only mentioned in {p.group_label}'
    return f'"{p.theme}" is {format_value("lift", p.lift)} more common in {p.group_label}'


def _comparison_detail(p: stats.PatternStats) -> str:
    """The figures behind the statement, for checking it."""
    return f'{format_value("share", p.rate_in)} of {p.group_label} vs {format_value("share", p.rate_out)} of other reviews'


def _pattern(block: Mapping, ctx: Context, errors: list[str]) -> dict:
    """A cross-analysis finding: a theme more common in a group than in the other reviews. Code computes the
    evidence and grades it; a theme that is not more common in the group at all is rejected."""
    theme = _text_field(block, "theme")
    try:
        p = stats.pattern_stats(theme, block.get("group"), ctx.themes, ctx.reviews_by_id)
    except (ValueError, TypeError) as error:
        raise BlockError(str(error)) from None
    if p.grade == "none":
        raise BlockError(f"not a pattern: {_comparison_detail(p)}, so it is not more common in that group")
    text, numbers = _filled(block, ctx, errors)
    observations = [o for o in _themes_by_name(ctx)[theme].observations if o.status in COUNTED_STATUSES]
    quotes = [
        {"review_id": review_id, "quote": o.quote, "resolved_by_vote": o.status == "resolved_by_vote"}
        for review_id in p.review_ids
        for o in observations
        if o.review_id == review_id
    ][:PATTERN_QUOTES]
    return {
        "type": "pattern",
        "theme": theme,
        "group": p.group_label,
        "text": text,
        "numbers": numbers,
        "grade": p.grade,  # "strong" or "possible"
        "comparison": _comparison(p),
        "detail": _comparison_detail(p),
        "lift": format_value("lift", p.lift) + ("" if p.lift == float("inf") else " more common"),
        "chance": "unlikely to be chance" if p.chance < stats.PATTERN_MAX_CHANCE else "could be chance",
        "support": p.support,
        "review_ids": list(p.review_ids),
        "quotes": quotes,
    }


ACTION_QUOTES = 2  # checked quotes code attaches to each action
ACTION_DETAIL_WORDS = 60  # PROVISIONAL (NOTES.md): the detailed recommendation shown when an action is clicked


def _action(block: Mapping, ctx: Context, errors: list[str]) -> dict:
    title = _plain(block, "title", ctx, errors)
    text, numbers = _filled(block, ctx, errors)
    names = _theme_names(block, ctx, errors)
    review_ids = _review_ids(block, ctx, errors)
    # Every action is backed by checked quotes: from the reviews it cites, in the themes it addresses.
    by_name = _themes_by_name(ctx)
    quotes = [
        {"review_id": review_id, "theme": name, "quote": o.quote, "resolved_by_vote": o.status == "resolved_by_vote"}
        for review_id in review_ids
        for name in names
        if name in by_name
        for o in by_name[name].observations
        if o.review_id == review_id and o.status in COUNTED_STATUSES
    ][:ACTION_QUOTES]
    if not quotes and not errors:
        errors.append("none of the cited reviews mentions the themes this action addresses; cite reviews from those themes")
    addresses = _addresses(names, ctx)
    not_ranked = [a["theme"] for a in addresses if a["rank"] is None]
    if not_ranked:
        errors.append(f"theme(s) with no counted reviews: {', '.join(not_ranked)}")
    # Shown when the action is clicked: a more detailed recommendation and, if it helps, one chart or stat.
    details = ""
    if block.get("details"):
        details, more_numbers = _filled({**block, "text": block["details"]}, ctx, errors)
        numbers += more_numbers
        if len(details.split()) > ACTION_DETAIL_WORDS:
            errors.append(f"'details' is too long ({len(details.split())} words); write at most {ACTION_DETAIL_WORDS} words")
    visual = _visual(block, ctx, errors) if block.get("visual") is not None else None
    return {
        "type": "action", "title": title, "text": text, "numbers": numbers, "addresses": addresses,
        "review_ids": review_ids, "quotes": quotes, "details": details, "visual": visual,
    }


def _addresses(names: Sequence[str], ctx: Context) -> list[dict]:
    """The themes an action addresses, with their rank from the ranking: problems first, then strengths, then any
    theme with no counted reviews (rank None). A name that is not a theme is left out."""
    ranking = stats.rank_themes(ctx.themes, ctx.reviews_by_id)
    rank = {s.theme.name: i for ranked in (ranking.problems, ranking.strengths) for i, s in enumerate(ranked, 1)}
    by_name = _themes_by_name(ctx)
    return sorted(
        ({"theme": name, "kind": by_name[name].kind, "rank": rank.get(name)} for name in names if name in by_name),
        key=lambda a: (a["rank"] is None, a["kind"] != "problem", a["rank"] or 0),
    )


# --- A failed action is still shown, marked "needs checking" -------------------------------------------


def _strings(value: Any) -> list[str]:
    return list(dict.fromkeys(v for v in value if isinstance(v, str))) if isinstance(value, list) else []


def _failed_action(block: Mapping, ctx: Context) -> dict:
    """What the page still shows of a failed action: title, themes, review ids and a plain reason. Nothing that
    could put an unchecked number on the page: no title with a typed number, no theme or review id that is not in
    the data, and no text if the AI typed a number or a number in the text could not be checked."""
    title, text = block.get("title"), block.get("text")
    has_title = isinstance(title, str) and bool(title.strip())
    has_text = isinstance(text, str) and bool(text.strip())
    typed_in_title = has_title and _typed_number(title, ctx)
    typed = typed_in_title or (has_text and _typed_number(text, ctx))

    filled, numbers, number_errors = None, [], []
    if has_text and not typed:
        try:
            filled, numbers = _filled(block, ctx, number_errors)
        except BlockError as error:
            number_errors.append(str(error))

    themes, review_ids = _strings(block.get("themes")), _strings(block.get("review_ids"))
    addresses = _addresses(themes, ctx)
    known_ids = [review_id for review_id in review_ids if review_id in ctx.reviews_by_id]
    by_name = _themes_by_name(ctx)
    quoted = any(_counted_ids(by_name[a["theme"]]) & set(known_ids) for a in addresses)

    checks = (  # the first that applies is the reason the manager sees
        (typed, "The AI typed a number that was not checked against the reviews, so the text is hidden."),
        (number_errors, "A number in the text could not be checked, so the text is hidden."),
        (not (has_title and has_text and themes and review_ids), "Its title, text, themes or reviews are missing."),
        (len(known_ids) < len(review_ids), "It cites a review that is not in the file."),
        (len(addresses) < len(themes), "It names a theme that was not found in the reviews."),
        (any(a["rank"] is None for a in addresses), "A theme it addresses has no counted reviews."),
        (not quoted, "No checked quote from its reviews supports it."),
    )
    shown = {
        "title": title if has_title and not typed_in_title else None,
        "addresses": addresses,
        "review_ids": known_ids,
        "reason": next((reason for applies, reason in checks if applies), "It did not pass the checks."),
    }
    if filled is not None and not number_errors:
        shown |= {"text": filled, "numbers": numbers}
    return shown


RENDERERS: dict[str, Callable[[Mapping, Context, list[str]], dict | None]] = {
    "insight": _insight,
    "heading": _heading,
    "text": _paragraph,
    "highlight": _paragraph,
    "stat": _stat,
    "quotes": _quotes,
    "table": _table,
    "bar_chart": _chart,
    "line_chart": _chart,
    "pie_chart": _pie,
    "pattern": _pattern,
    "action": _action,
}


# Pages: the agent places most blocks on one of these pages; action and pattern blocks have fixed pages.
PAGES = ("issues", "strengths", "patterns")
FIXED_PAGES = {"action": "actions", "pattern": "patterns"}


def page_of(block: Any) -> str | None:
    """The page a block goes on, if it can be told: fixed by its type, or a valid page chosen by the agent."""
    if not isinstance(block, Mapping):
        return None
    if block.get("type") in FIXED_PAGES:
        return FIXED_PAGES[block["type"]]
    return block.get("page") if block.get("page") in PAGES else None


def _check_page(block: Mapping, errors: list[str]) -> None:
    kind, page = block["type"], block.get("page")
    if kind in FIXED_PAGES:
        if page not in (None, FIXED_PAGES[kind]):
            errors.append(f"{kind} blocks go on the {FIXED_PAGES[kind]} page: set page to {FIXED_PAGES[kind]!r} or null")
    elif page not in PAGES:
        errors.append(f"'page' must be one of: {', '.join(PAGES)} (got {page!r})")


def render_block(block: Any, ctx: Context) -> tuple[dict | None, list[str]]:
    """(page data, []) for a valid block, or (None, [what is wrong, ...])."""
    if not isinstance(block, Mapping) or block.get("type") not in RENDERERS:
        kind = block.get("type") if isinstance(block, Mapping) else block
        return None, [f"unknown block type {kind!r}; use one of: {', '.join(RENDERERS)}"]
    errors: list[str] = []
    _check_page(block, errors)
    try:
        rendered = RENDERERS[block["type"]](block, ctx, errors)
    except BlockError as error:
        errors.append(str(error))
    if errors:
        return None, errors
    return {**rendered, "page": page_of(block)}, []


# --- The whole ledger -----------------------------------------------------------------------------------


def check_blocks(blocks: Any, ctx: Context) -> list[str]:
    """Every problem in the agent's draft, numbered by block, to send back for a redraft."""
    if not isinstance(blocks, list):
        return ["the report must be a list of blocks"]
    capped = _over_the_page_cap(blocks)
    messages = []
    for number, block in enumerate(blocks, 1):
        kind = block.get("type") if isinstance(block, Mapping) else None
        errors = render_block(block, ctx)[1] + ([capped[number - 1]] if number - 1 in capped else [])
        messages += [f"block {number} ({kind}): {error}" for error in errors]
    return messages


def _over_the_page_cap(blocks: Sequence[Any]) -> dict[int, str]:
    """Insight blocks beyond MAX_INSIGHTS_PER_PAGE on a page, by position, with the message for the agent."""
    per_page: Counter = Counter()
    capped = {}
    for index, block in enumerate(blocks):
        page = page_of(block)
        if isinstance(block, Mapping) and block.get("type") in INSIGHT_TYPES and page:
            per_page[page] += 1
            if per_page[page] > MAX_INSIGHTS_PER_PAGE:
                capped[index] = (
                    f"the {page} page already has {MAX_INSIGHTS_PER_PAGE} insights; keep only the most important ones"
                )
    return capped


def _in_priority_order(report: list[dict]) -> list[dict]:
    """The report with the actions page in priority order, decided by code, never by the agent: by the
    highest-ranked theme each action addresses (problems before strengths, as everywhere), ties by title;
    failed actions last, in the same order among themselves. Blocks on other pages keep their places."""

    def priority(block: dict) -> tuple:
        failed = block["type"] != "action"
        top = (block["addresses"] or [{"rank": None}])[0]  # _addresses puts the highest-ranked theme first
        if top["rank"] is None:
            return (failed, True)
        return (failed, False, top["kind"] != "problem", top["rank"], (block["title"] or "").casefold())

    ordered = sorted((block for block in report if block["page"] == "actions"), key=priority)
    # Each action that passed the checks gets its place in this list: Priority 1, 2, 3... as shown on the page.
    for number, block in enumerate((b for b in ordered if b["type"] == "action"), 1):
        block["priority"] = number
    actions = iter(ordered)
    return [next(actions) if block["page"] == "actions" else block for block in report]


def build_ledger(blocks: Sequence[Any], ctx: Context) -> dict:
    """Page data: the agent's report (failing blocks replaced by a flagged notice, which for a failed action also
    carries what can safely be shown of it; actions in priority order), the full ranking and the flagged items. The
    ranking and the flagged items are always added; the agent cannot remove them. Insight blocks over the page cap
    are left out and listed in "left_out"."""
    report, left_out = [], []
    capped = _over_the_page_cap(blocks)
    for index, block in enumerate(blocks):
        if index in capped:  # still over the cap after the redrafts: left out, but listed
            left_out.append({"type": block.get("type"), "page": page_of(block), "reason": capped[index]})
            continue
        rendered, errors = render_block(block, ctx)
        if not errors:
            report.append(rendered)
            continue
        flagged_block = {
            "type": "flagged_block",
            "reason": FAILED_BLOCK_REASON,  # for managers
            "errors": errors,  # technical, for the team
            "page": page_of(block) or "issues",  # a block with no valid page still has somewhere to go
        }
        if isinstance(block, Mapping) and block.get("type") == "action":
            flagged_block |= _failed_action(block, ctx)  # with its own, more exact reason
        report.append(flagged_block)
    report = _in_priority_order(report)
    # Only the strongest patterns are shown (strong first, then by support; ties keep the agent's order).
    pattern_at = [i for i, b in enumerate(report) if b["type"] == "pattern"]
    strongest = sorted(pattern_at, key=lambda i: (report[i]["grade"] != "strong", -report[i]["support"]))
    dropped = set(strongest[MAX_PATTERNS:])
    left_out += [{"type": "pattern", "page": "patterns", "reason": f"only the {MAX_PATTERNS} strongest patterns are shown"}] * len(dropped)
    report = [b for i, b in enumerate(report) if i not in dropped]
    # Cross-analysis findings, strongest first (code decides the order): for the patterns page and the home summary.
    patterns = sorted(
        (
            {"block": index, "theme": b["theme"], "group": b["group"], "grade": b["grade"], "support": b["support"]}
            for index, b in enumerate(report)
            if b["type"] == "pattern"
        ),
        key=lambda p: (p["grade"] != "strong", -p["support"]),
    )
    ranking, flagged = _ranking_section(ctx), _flagged_section(ctx)
    totals = {
        "reviews_analysed": len(ctx.reviews_by_id),
        "smaller_problems": sum(not entry["main"] for entry in ranking["problems"]),
        "smaller_strengths": sum(not entry["main"] for entry in ranking["strengths"]),
        "needs_checking": len(flagged),
        "failed_actions": sum(b["type"] == "flagged_block" and b["page"] == "actions" for b in report),
        "impact_note": SMALL_FILE_NOTE if len(ctx.reviews_by_id) < SMALL_FILE_REVIEWS else "",
    }
    return {
        "totals": totals,
        "report": report,
        "patterns": patterns,
        "ranking": ranking,
        "flagged": flagged,
        "reviews": _cited_reviews(ctx, report, ranking, flagged),
        "evidence": _evidence(ctx),  # each review's counted quotes by theme: what a clicked card shows
        "left_out": left_out,  # insight blocks over the page cap: not shown, listed for the team
    }


FAILED_BLOCK_REASON = "This part of the report could not be checked against the reviews, so it is not shown."


def _cited_reviews(ctx: Context, report: list[dict], ranking: dict, flagged: list[dict]) -> dict[str, dict]:
    """The full text of every review the page cites, so a review id can open the review and the quote can be
    highlighted in it. Never the buyer (CLAUDE.md)."""
    cited = {item["review_id"] for item in flagged}
    cited |= {i for entries in ranking.values() for entry in entries for i in entry["review_ids"]}
    for block in report:
        cited |= set(block.get("review_ids") or [])
        cited |= {quote["review_id"] for quote in block.get("quotes") or []}
    return {
        review_id: {
            "product": ctx.reviews_by_id[review_id].product,
            "date": ctx.reviews_by_id[review_id].date.isoformat(),
            "rating": ctx.reviews_by_id[review_id].rating,
            "comment": ctx.reviews_by_id[review_id].comment,
        }
        for review_id in sorted(cited)
        if review_id in ctx.reviews_by_id
    }


def _evidence(ctx: Context) -> dict[str, list[dict[str, str]]]:
    """Every counted quote (verified or resolved by vote, never flagged), per review, with its theme, in theme order.
    The page shows no quotes until a card is clicked; then it lists the card's reviews with these quotes marked."""
    evidence: dict[str, list[dict[str, str]]] = {}
    for theme in ctx.themes:
        for o in theme.observations:
            if o.status in COUNTED_STATUSES and o.review_id in ctx.reviews_by_id:
                evidence.setdefault(o.review_id, []).append({"theme": theme.name, "quote": o.quote})
    return evidence


RANKING_QUOTES = 2  # checked quotes code attaches to each ranked theme
SMALL_FILE_REVIEWS = 30  # PROVISIONAL (NOTES.md): below this, rating impacts are flagged as rough estimates
SMALL_FILE_NOTE = "Based on fewer than 30 reviews: the rating impacts are rough estimates."


NOT_LINKED_GAP = 0.05  # a gap below this (it rounds to 0.0 stars) or pointing the other way is "not linked"


def impact_label(s: stats.ThemeStats) -> str:
    """For the card, "Impact on rating: -2.8★": how much lower (problem) or higher (strength) the theme's reviews are
    rated than the other reviews; "" when it is not linked to lower (or higher) ratings."""
    if s.gap < NOT_LINKED_GAP:
        return ""
    return f"{'−' if s.theme.kind == 'problem' else '+'}{s.gap:.1f}★"


def impact_text(s: stats.ThemeStats) -> str:
    """The same in words, for the agent's theme index."""
    if s.gap < NOT_LINKED_GAP:
        return f"mentioned, but not linked to {'lower' if s.theme.kind == 'problem' else 'higher'} ratings"
    return f"its reviews are rated {s.gap:.1f}★ {'lower' if s.theme.kind == 'problem' else 'higher'} than the others"


def _theme_quotes(theme: Theme) -> list[dict]:
    """Up to RANKING_QUOTES counted quotes for a theme: one per review first (in review id order), then a second
    quote from the same review if there is room. The same quote is never shown twice."""
    unique = {(o.review_id, o.quote): o for o in theme.observations if o.status in COUNTED_STATUSES}
    counted = sorted(unique.values(), key=lambda o: o.review_id)
    first: dict[str, Observation] = {}
    for o in counted:
        first.setdefault(o.review_id, o)
    chosen = [*first.values(), *(o for o in counted if first[o.review_id] is not o)][:RANKING_QUOTES]
    return [
        {"review_id": o.review_id, "quote": o.quote, "resolved_by_vote": o.status == "resolved_by_vote"} for o in chosen
    ]


def _ranking_section(ctx: Context) -> dict:
    ranking = stats.rank_themes(ctx.themes, ctx.reviews_by_id)

    def entry(rank: int, s: stats.ThemeStats, main: bool) -> dict:
        return {
            "rank": rank,  # place among themes of the same kind, from 1; the same number actions show
            "theme": s.theme.name,
            "kind": s.theme.kind,
            "review_count": s.review_count,
            "share": format_value("share", s.share),
            "average_rating": format_value("average_rating", s.average_rating),
            "review_ids": list(s.review_ids),
            "main": main,
            "resolved_by_vote": sum(1 for o in s.theme.observations if o.status == "resolved_by_vote"),
            "quotes": _theme_quotes(s.theme),
            # Rating impact, the ranking key (CLAUDE.md "Ranking"), in words for the card.
            "impact_text": impact_text(s),
            "impact": impact_label(s),
            "others_average": "" if s.others_average is None else format_value("average_rating", s.others_average),
        }

    # main: the top themes that are big enough are cards; the rest go under "More topics" (stats.main_flags).
    return {
        kind: [entry(rank, s, main) for rank, (s, main) in enumerate(zip(ranked, stats.main_flags(ranked)), 1)]
        for kind, ranked in (("problems", ranking.problems), ("strengths", ranking.strengths))
    }


def _flagged_section(ctx: Context) -> list[dict]:
    items = [o for theme in ctx.themes for o in theme.observations if o.status == "flagged"] + list(ctx.flagged)
    seen, section = set(), []
    for o in items:
        if (o.review_id, o.quote) not in seen:
            seen.add((o.review_id, o.quote))
            section.append({
                "review_id": o.review_id, "kind": o.kind, "topic": o.topic, "quote": o.quote,
                "reason": o.flag_reason or "could not be checked",
                "page": "issues" if o.kind == "problem" else "strengths",
            })
    return section
