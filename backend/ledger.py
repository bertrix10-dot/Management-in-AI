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
INSIGHT_TYPES = ("text", "highlight", "stat", "quotes", "table", "bar_chart", "line_chart", "pie_chart")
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


def resolve_value(ref: Any, ctx: Context) -> tuple[str, str]:
    """{"ref" (or "tool" and "args"), "row": {column: value}, "column", optional "scope"} -> (the formatted value,
    what it covers). "row" may be left out when the tool returns a single row. A declared scope must match."""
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
    call = ctx.calls[ref["ref"]] if isinstance(ref.get("ref"), str) else ref
    scope = scope_of(call, selector)
    if ref.get("scope") is not None:
        _check_declared_scope(ref["scope"], scope, source)
    return format_value(column, matches[0][table.columns.index(column)]), _describe(scope)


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
    and the numbers it holds, each with what it covers (shown to the manager next to the text)."""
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
    numbers = [{"value": value, "covers": covers} for value, covers in filled.values()]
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


def _stat(block: Mapping, ctx: Context, errors: list[str]) -> dict:
    label = _plain(block, "label", ctx, errors)
    if "value" not in block:
        raise BlockError('"value" is missing: give a source with "tool", "args", "row" and "column"')
    value, covers = resolve_value(block["value"], ctx)
    return {"type": "stat", "label": label, "value": value, "covers": covers}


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
    groups: dict[str, list] = {}
    for row in table.rows:
        name = str(row[table.columns.index(series)]) if series is not None else y
        groups.setdefault(name, []).append([row[x_at], row[y_at]])
    if block["type"] == "line_chart":
        if x == "month":
            _fill_empty_months(groups)
        for points in groups.values():
            points.sort(key=lambda point: str(point[0]))
    return {
        "type": block["type"],
        "title": title,
        "x": x,
        "y": y,
        "y_unit": _unit(y),
        "series": [{"name": name, "points": groups[name]} for name in sorted(groups)],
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
    rows = sorted(((str(r[x_at]), r[y_at]) for r in table.rows if r[y_at] > 0), key=lambda row: (-row[1], row[0]))
    if not rows:
        raise BlockError("the source has nothing to show: every count is 0")
    top, rest = rows[:PIE_SLICES], rows[PIE_SLICES:]
    slices = top + ([("Other", sum(value for _, value in rest))] if rest else [])
    total = sum(value for _, value in rows)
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


PATTERN_QUOTES = 2  # checked quotes code attaches to each pattern


def _comparison(p: stats.PatternStats) -> str:
    return (
        f'"{p.theme}" appears in {format_value("share", p.rate_in)} of {p.group_label}, '
        f'vs {format_value("share", p.rate_out)} of the other reviews'
    )


def _pattern(block: Mapping, ctx: Context, errors: list[str]) -> dict:
    """A cross-analysis finding: a theme more common in a group than in the other reviews. Code computes the
    evidence and grades it; a theme that is not more common in the group at all is rejected."""
    theme = _text_field(block, "theme")
    try:
        p = stats.pattern_stats(theme, block.get("group"), ctx.themes, ctx.reviews_by_id)
    except (ValueError, TypeError) as error:
        raise BlockError(str(error)) from None
    if p.grade == "none":
        raise BlockError(f"not a pattern: {_comparison(p)}, so it is not more common in that group")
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
        "lift": format_value("lift", p.lift) + ("" if p.lift == float("inf") else " more common"),
        "chance": "unlikely to be chance" if p.chance < stats.PATTERN_MAX_CHANCE else "could be chance",
        "support": p.support,
        "review_ids": list(p.review_ids),
        "quotes": quotes,
    }


ACTION_QUOTES = 2  # checked quotes code attaches to each action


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
    ranking = stats.rank_themes(ctx.themes, ctx.reviews_by_id)
    rank = {s.theme.name: (s.theme.kind, i) for ranked in (ranking.problems, ranking.strengths) for i, s in enumerate(ranked, 1)}
    not_ranked = [name for name in names if name in _themes_by_name(ctx) and name not in rank]
    if not_ranked:
        errors.append(f"theme(s) with no counted reviews: {', '.join(not_ranked)}")
    addresses = sorted(
        ({"theme": name, "kind": rank[name][0], "rank": rank[name][1]} for name in names if name in rank),
        key=lambda a: (a["kind"] != "problem", a["rank"]),
    )
    return {
        "type": "action", "title": title, "text": text, "numbers": numbers, "addresses": addresses,
        "review_ids": review_ids, "quotes": quotes,
    }


RENDERERS: dict[str, Callable[[Mapping, Context, list[str]], dict | None]] = {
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


def build_ledger(blocks: Sequence[Any], ctx: Context) -> dict:
    """Page data: the agent's report (failing blocks replaced by a flagged notice), the full ranking and
    the flagged items. The ranking and the flagged items are always added; the agent cannot remove them."""
    report, left_out = [], []
    capped = _over_the_page_cap(blocks)
    for index, block in enumerate(blocks):
        if index in capped:  # still over the cap after the redrafts: left out, but listed
            left_out.append({"type": block.get("type"), "page": page_of(block), "reason": capped[index]})
            continue
        rendered, errors = render_block(block, ctx)
        if not errors:
            report.append(rendered)
        else:
            report.append({
                "type": "flagged_block",
                "reason": FAILED_BLOCK_REASON,  # for managers
                "errors": errors,  # technical, for the team
                "page": page_of(block) or "issues",  # a block with no valid page still has somewhere to go
            })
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
    return {
        "totals": {"reviews_analysed": len(ctx.reviews_by_id)},
        "report": report,
        "patterns": patterns,
        "ranking": ranking,
        "flagged": flagged,
        "reviews": _cited_reviews(ctx, report, ranking, flagged),
        "left_out": left_out,  # insight blocks over the page cap: not shown, listed for the team
    }


RANKING_QUOTES = 2  # checked quotes per theme card on Issues and Strengths
FAILED_BLOCK_REASON ="This part of the report could not be checked against the reviews, so it is not shown."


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


def _ranking_section(ctx: Context) -> dict:
    ranking = stats.rank_themes(ctx.themes, ctx.reviews_by_id)

    def entry(s: stats.ThemeStats, main: bool) -> dict:
        return {
            "theme": s.theme.name,
            "kind": s.theme.kind,
            "review_count": s.review_count,
            "share": format_value("share", s.share),
            "average_rating": format_value("average_rating", s.average_rating),
            "review_ids": list(s.review_ids),
            "main": main,
            "resolved_by_vote": sum(1 for o in s.theme.observations if o.status == "resolved_by_vote"),
            # Checked quotes for the theme's card (the page highlights them in the review text).
            "quotes": [
                {"review_id": o.review_id, "quote": o.quote, "resolved_by_vote": o.status == "resolved_by_vote"}
                for o in s.theme.observations
                if o.status in COUNTED_STATUSES
            ][:RANKING_QUOTES],
        }

    return {
        kind: [entry(s, main) for s, main in zip(ranked, stats.main_flags(ranked))]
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
