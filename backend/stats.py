# All counts and percentages, computed in code, never by the model.
# Also the analysis tools the report agent calls (crosstab, co-occurrence, trends, anomalies, ...).
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from backend.extract import COUNTED_STATUSES
from backend.loader import Review
from backend.themes import Theme


@dataclass(frozen=True)
class ThemeStats:
    theme: Theme
    review_ids: tuple[str, ...]  # different reviews behind the theme, counted observations only, sorted
    review_count: int
    average_rating: float  # each review counted once
    share: float  # review_count / all reviews in the file, from 0 to 1
    # Ranking score (CLAUDE.md "Ranking"): the gap, pulled towards 0 for small themes (n / (n + IMPACT_SHRINK)),
    # times the share of reviews to the power IMPACT_REACH_POWER. 0 or below: not linked to lower (higher) ratings.
    impact: float = 0.0
    others_average: float | None = None  # average rating of the reviews that do not mention the theme
    # Severity, shown on the card as "Impact on rating": how much lower (problems) or higher (strengths) the theme's
    # reviews are rated than the other reviews, in stars. 0 or below: not linked to lower (higher) ratings.
    gap: float = 0.0


IMPACT_SHRINK = 3  # PROVISIONAL (NOTES.md): in the ranking, a theme's gap counts n / (n + 3): 1 review -> 25%, 3 -> 50%, 12 -> 80%
IMPACT_REACH_POWER = 0.5  # PROVISIONAL (NOTES.md): how much being common counts (1 = in proportion, 0 = not at all)


@dataclass(frozen=True)
class Ranking:
    problems: list[ThemeStats] = field(default_factory=list)
    strengths: list[ThemeStats] = field(default_factory=list)


def theme_stats(theme: Theme, reviews_by_id: Mapping[str, Review]) -> ThemeStats | None:
    """Counts for one theme, or None if none of its observations count (all flagged)."""
    review_ids = tuple(sorted({o.review_id for o in theme.observations if o.status in COUNTED_STATUSES}))
    if not review_ids:
        return None
    ratings = [reviews_by_id[review_id].rating for review_id in review_ids]
    average = sum(ratings) / len(ratings)
    in_theme = set(review_ids)
    others = [review.rating for review_id, review in reviews_by_id.items() if review_id not in in_theme]
    others_average = sum(others) / len(others) if others else None
    share = len(review_ids) / len(reviews_by_id)
    gap = 0.0 if others_average is None else others_average - average  # how much lower its reviews are rated
    if theme.kind == "strength":
        gap = -gap  # for a strength: how much higher
    weight = len(review_ids) / (len(review_ids) + IMPACT_SHRINK)  # a small group's gap is less certain
    return ThemeStats(
        theme=theme,
        review_ids=review_ids,
        review_count=len(review_ids),
        average_rating=average,
        share=share,
        impact=gap * weight * share ** IMPACT_REACH_POWER,
        others_average=others_average,
        gap=gap,
    )


def rank_themes(themes: Iterable[Theme], reviews_by_id: Mapping[str, Review]) -> Ranking:
    """Problems and strengths ranked separately, by rating impact; ties: more reviews, then lower average rating,
    then name (CLAUDE.md "Ranking")."""
    ranking = Ranking()
    for theme in themes:
        stats = theme_stats(theme, reviews_by_id)
        if stats is not None:
            (ranking.problems if theme.kind == "problem" else ranking.strengths).append(stats)
    for ranked in (ranking.problems, ranking.strengths):
        # Rating impact first; ties: more reviews, then the lower average rating, then the name (a stable order).
        ranked.sort(key=lambda s: (-round(s.impact, 9), -s.review_count, s.average_rating, s.theme.name))
    return ranking


MAIN_MIN_REVIEWS = 3  # PROVISIONAL (NOTES.md): a theme is in the main list with at least this many reviews...
MAIN_MIN_SHARE = 0.01  # ...and at least this share of all reviews. Smaller themes are collapsed, never dropped.


def is_main(stats: ThemeStats) -> bool:
    """True if the theme is big enough for the main list of the ledger; False if it goes in the collapsed section."""
    return stats.review_count >= MAIN_MIN_REVIEWS and stats.share >= MAIN_MIN_SHARE


MAIN_MAX_CARDS = 6  # PROVISIONAL (NOTES.md): at most this many cards per page (a 3x2 matrix); the rest go under "More topics"


def main_flags(ranked: Sequence[ThemeStats]) -> list[bool]:
    """For one ranked list (problems or strengths): which themes are cards in the main list. The first
    MAIN_MAX_CARDS themes, in ranking order, that are big enough: a theme too small for a card does not use one up.
    Everything else is collapsed, never dropped."""
    flags, cards = [], 0
    for s in ranked:
        card = is_main(s) and cards < MAIN_MAX_CARDS
        cards += card
        flags.append(card)
    return flags


# --- Analysis tools for the report agent ---------------------------------------------------------
# Each returns a small Table: rows largest first, capped, plus how many rows there were before the cap,
# so the agent knows when something was left out. Only counted observations (not flagged) are used.

MAX_ROWS = 20  # PROVISIONAL (NOTES.md): rows per tool result
MAX_QUOTES = 5  # PROVISIONAL (NOTES.md): quotes per tool result
SNIPPET_CONTEXT = 60  # characters shown on each side of a keyword match
DIMENSIONS = ("theme", "product", "month", "rating", "buyer_type")


@dataclass(frozen=True)
class Table:
    columns: tuple[str, ...]
    rows: tuple[tuple, ...]
    total_rows: int  # before the cap


def _table(columns: Sequence[str], rows: Iterable[tuple], cap: int) -> Table:
    rows = list(rows)
    return Table(columns=tuple(columns), rows=tuple(rows[:cap]), total_rows=len(rows))


def _counted_themes_by_review(themes: Iterable[Theme]) -> dict[str, set[str]]:
    by_review: dict[str, set[str]] = defaultdict(set)
    for theme in themes:
        for observation in theme.observations:
            if observation.status in COUNTED_STATUSES:
                by_review[observation.review_id].add(theme.name)
    return by_review


def _buyer_types(reviews_by_id: Mapping[str, Review]) -> dict[str, str]:
    """returning: the buyer has more than one review in the file; one-time: exactly one; unknown: no buyer."""
    reviews_per_buyer = Counter(r.buyer_key for r in reviews_by_id.values() if r.buyer_key)
    return {
        r.id: "unknown" if not r.buyer_key else "returning" if reviews_per_buyer[r.buyer_key] > 1 else "one-time"
        for r in reviews_by_id.values()
    }


def crosstab(
    a: str,
    b: str,
    themes: Iterable[Theme],
    reviews_by_id: Mapping[str, Review],
    where: Mapping[str, str] | None = None,
) -> Table:
    """Number of different reviews for each pair of values of two dimensions, optionally filtered.

    Dimensions: theme, product, month (YYYY-MM), rating (1-5), buyer_type (returning / one-time / unknown).
    """
    where = where or {}
    for dimension in (a, b, *where):
        if dimension not in DIMENSIONS:
            raise ValueError(f"unknown dimension {dimension!r}; use one of: {', '.join(DIMENSIONS)}")
    if a == b:
        raise ValueError("crosstab needs two different dimensions")
    themes_by_review = _counted_themes_by_review(themes)
    buyer_types = _buyer_types(reviews_by_id)

    def values(review: Review, dimension: str) -> set[str]:
        if dimension == "theme":
            return themes_by_review.get(review.id, set())
        if dimension == "product":
            return {review.product or "(unknown)"}
        if dimension == "month":
            return {review.date.strftime("%Y-%m")}
        if dimension == "rating":
            return {str(review.rating)}
        return {buyer_types[review.id]}

    counts: Counter[tuple[str, str]] = Counter()
    for review in reviews_by_id.values():
        if any(value not in values(review, dimension) for dimension, value in where.items()):
            continue
        for value_a in values(review, a):
            for value_b in values(review, b):
                counts[(value_a, value_b)] += 1
    rows = sorted(((va, vb, n) for (va, vb), n in counts.items()), key=lambda row: (-row[2], row[0], row[1]))
    return _table((a, b, "reviews"), rows, MAX_ROWS)


STAR_RATINGS = ("5", "4", "3", "2", "1")  # the order star-rating charts show them in


def fill_star_ratings(table: Table, where: Mapping[str, str] | None = None) -> Table:
    """For a star-rating chart: a crosstab with rating as one of its two dimensions, with every rating from 5 down
    to 1 and a 0 where there is no review. A crosstab filtered by rating is returned as it is: ratings left out by
    the filter are not zero. Used for charts only, so the agent's tool results do not grow."""
    if "rating" in (where or {}):
        return table
    at = table.columns.index("rating")
    others = list(dict.fromkeys(row[1 - at] for row in table.rows))  # in the tool's order: largest first
    counts = {(row[at], row[1 - at]): row[2] for row in table.rows}
    rows = []
    for star in STAR_RATINGS:
        for other in others:
            count = counts.get((star, other), 0)
            rows.append((star, other, count) if at == 0 else (other, star, count))
    return Table(columns=table.columns, rows=tuple(rows), total_rows=len(rows))


def co_occurrence(theme_name: str, themes: Iterable[Theme]) -> Table:
    """Other themes that appear in the same reviews as this one, and what share of this theme's reviews they cover."""
    themes = list(themes)
    if theme_name not in {theme.name for theme in themes}:
        raise ValueError(f"unknown theme {theme_name!r}")
    themes_by_review = _counted_themes_by_review(themes)
    target_reviews = [review_id for review_id, names in themes_by_review.items() if theme_name in names]
    shared = Counter(name for review_id in target_reviews for name in themes_by_review[review_id] if name != theme_name)
    rows = sorted(((name, n, n / len(target_reviews)) for name, n in shared.items()), key=lambda row: (-row[1], row[0]))
    return _table(("theme", "shared_reviews", "share"), rows, MAX_ROWS)


def keyword_search(keyword: str, reviews_by_id: Mapping[str, Review]) -> Table:
    """Reviews whose comment contains the keyword as whole words, any case, with a short snippet around it."""
    keyword = " ".join(keyword.split())
    if not keyword:
        raise ValueError("keyword is empty")
    pattern = re.compile(r"(?<!\w)" + re.escape(keyword) + r"(?!\w)", re.IGNORECASE)
    rows = []
    for review in sorted(reviews_by_id.values(), key=lambda r: r.id):
        match = pattern.search(review.comment)
        if match:
            start, end = max(0, match.start() - SNIPPET_CONTEXT), match.end() + SNIPPET_CONTEXT
            snippet = ("…" if start > 0 else "") + review.comment[start:end] + ("…" if end < len(review.comment) else "")
            rows.append((review.id, snippet))
    return _table(("review_id", "snippet"), rows, MAX_ROWS)


def quotes_for_reviews(review_ids: Sequence[str], themes: Iterable[Theme]) -> Table:
    """The counted quotes from these reviews, in the order the ids were given, with the theme each belongs to."""
    themes = list(themes)
    rows = [
        (review_id, theme.name, observation.quote)
        for review_id in review_ids
        for theme in themes
        for observation in theme.observations
        if observation.review_id == review_id and observation.status in COUNTED_STATUSES
    ]
    return _table(("review_id", "theme", "quote"), rows, MAX_QUOTES)


# PROVISIONAL thresholds (NOTES.md). The emerging-themes window is not here: the agent chooses it per call.
HIGH_RATINGS = (4, 5)  # a problem mentioned in these is a rating-text mismatch
LOW_RATINGS = (1, 2)  # a strength mentioned in these is a rating-text mismatch
EMERGING_MIN_REVIEWS = 3  # at least this many reviews in the recent window...
EMERGING_GROWTH = 2  # ...and at least this many times the previous window
SPIKE_MIN_REVIEWS = 5  # a spike day has at least this many reviews...
SPIKE_FACTOR = 3  # ...and at least this many times the average day
BURST_MIN_REVIEWS = 3  # one buyer posting at least this many reviews in one day


def _counted_ids(theme: Theme) -> set[str]:
    return {o.review_id for o in theme.observations if o.status in COUNTED_STATUSES}


def _find_theme(name: str, themes: Iterable[Theme]) -> Theme:
    for theme in themes:
        if theme.name == name:
            return theme
    raise ValueError(f"unknown theme {name!r}")


def theme_summary(theme_name: str, themes: Iterable[Theme], reviews_by_id: Mapping[str, Review]) -> Table:
    """One theme's review count, share of all reviews and average rating, as a one-row table."""
    stats = theme_stats(_find_theme(theme_name, themes), reviews_by_id)
    if stats is None:
        raise ValueError(f"theme {theme_name!r} has no counted reviews (all its items are flagged)")
    row = (stats.theme.name, stats.theme.kind, stats.review_count, stats.share, stats.average_rating)
    return _table(("theme", "kind", "review_count", "share", "average_rating"), [row], MAX_ROWS)


def compare_periods(
    period_a: tuple[date, date],
    period_b: tuple[date, date],
    themes: Iterable[Theme],
    reviews_by_id: Mapping[str, Review],
) -> Table:
    """Each theme's reviews and share in two periods (dates included). Share is out of that period's reviews.
    Change = share_b - share_a; biggest changes first."""

    def ids_in(period: tuple[date, date], label: str) -> set[str]:
        start, end = period
        if start > end:
            raise ValueError(f"period {label}: start {start} is after end {end}")
        ids = {r.id for r in reviews_by_id.values() if start <= r.date <= end}
        if not ids:
            raise ValueError(f"no reviews in period {label} ({start} to {end})")
        return ids

    ids_a, ids_b = ids_in(period_a, "A"), ids_in(period_b, "B")
    rows = []
    for theme in themes:
        counted = _counted_ids(theme)
        in_a, in_b = len(counted & ids_a), len(counted & ids_b)
        if in_a or in_b:
            share_a, share_b = in_a / len(ids_a), in_b / len(ids_b)
            rows.append((theme.name, theme.kind, in_a, share_a, in_b, share_b, share_b - share_a))
    rows.sort(key=lambda row: (-abs(row[6]), row[0]))
    return _table(("theme", "kind", "reviews_a", "share_a", "reviews_b", "share_b", "change"), rows, MAX_ROWS)


def contrast_products(
    problem_theme: str, strength_theme: str, themes: Iterable[Theme], reviews_by_id: Mapping[str, Review]
) -> Table:
    """Per product: reviews behind a problem theme and behind a strength theme (e.g. sizing criticised vs. praised)."""
    themes = list(themes)
    problem, strength = _find_theme(problem_theme, themes), _find_theme(strength_theme, themes)
    if problem.kind != "problem":
        raise ValueError(f"{problem_theme!r} is not a problem theme")
    if strength.kind != "strength":
        raise ValueError(f"{strength_theme!r} is not a strength theme")
    per_product: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for column, theme in enumerate((problem, strength)):
        for review_id in _counted_ids(theme):
            per_product[reviews_by_id[review_id].product or "(unknown)"][column] += 1
    rows = sorted(((p, n[0], n[1]) for p, n in per_product.items()), key=lambda row: (-(row[1] + row[2]), row[0]))
    return _table(("product", "problem_reviews", "strength_reviews"), rows, MAX_ROWS)


def silent_reviews(themes: Iterable[Theme], reviews_by_id: Mapping[str, Review]) -> Table:
    """Reviews nothing was extracted from (rating only, or a comment with no problem or strength), per product
    and rating. A review whose items were all flagged is not silent: it is flagged."""
    extracted = {o.review_id for theme in themes for o in theme.observations}
    totals: Counter[tuple[str, str]] = Counter()
    silent: Counter[tuple[str, str]] = Counter()
    for review in reviews_by_id.values():
        key = (review.product or "(unknown)", str(review.rating))
        totals[key] += 1
        if review.id not in extracted:
            silent[key] += 1
    rows = sorted(
        ((product, rating, n, totals[(product, rating)], n / totals[(product, rating)]) for (product, rating), n in silent.items()),
        key=lambda row: (-row[2], row[0], row[1]),
    )
    return _table(("product", "rating", "silent_reviews", "reviews", "share"), rows, MAX_ROWS)


def buyer_history(themes: Iterable[Theme], reviews_by_id: Mapping[str, Review], buyer: str | None = None) -> Table:
    """Returning buyers' reviews in date order, with rating and themes. Buyers with most reviews first.
    Optionally one buyer only (by anonymous key)."""
    themes_by_review = _counted_themes_by_review(themes)
    buyer_types = _buyer_types(reviews_by_id)
    returning = [
        r for r in reviews_by_id.values() if buyer_types[r.id] == "returning" and (buyer is None or r.buyer_key == buyer)
    ]
    reviews_per_buyer = Counter(r.buyer_key for r in returning)
    returning.sort(key=lambda r: (-reviews_per_buyer[r.buyer_key], r.buyer_key, r.date, r.id))
    rows = [
        (r.buyer_key, r.date.isoformat(), r.id, r.rating, "; ".join(sorted(themes_by_review.get(r.id, ()))))
        for r in returning
    ]
    return _table(("buyer", "date", "review_id", "rating", "themes"), rows, MAX_ROWS)


def rating_mismatch(themes: Iterable[Theme], reviews_by_id: Mapping[str, Review]) -> Table:
    """Problems mentioned in high ratings (4-5) and strengths mentioned in low ratings (1-2), per theme."""
    rows = []
    for theme in themes:
        ids = _counted_ids(theme)
        if not ids:
            continue
        unexpected = HIGH_RATINGS if theme.kind == "problem" else LOW_RATINGS
        mismatched = sum(1 for review_id in ids if reviews_by_id[review_id].rating in unexpected)
        if mismatched:
            rows.append((theme.name, theme.kind, mismatched, len(ids), mismatched / len(ids)))
    rows.sort(key=lambda row: (-row[2], row[0]))
    return _table(("theme", "kind", "mismatched_reviews", "theme_reviews", "share"), rows, MAX_ROWS)


def emerging_themes(
    themes: Iterable[Theme],
    reviews_by_id: Mapping[str, Review],
    *,
    window_days: int | None = None,
    window_share: float | None = None,
) -> Table:
    """Themes growing fast: the recent window against an equal window just before it. The window ends at the
    newest review in the file (not today). The agent chooses it, either in days (window_days=10) or as a share
    of the file's timeline (window_share=0.2 = the last 20%); code turns a share into whole days."""
    if (window_days is None) == (window_share is None):
        raise ValueError("give exactly one of window_days or window_share")
    dates = [r.date for r in reviews_by_id.values()]
    if not dates:
        raise ValueError("no reviews")
    if window_share is not None:
        if not 0 < window_share <= 0.5:
            raise ValueError("window_share must be above 0 and at most 0.5, so two equal windows fit in the timeline")
        window_days = max(1, int(((max(dates) - min(dates)).days + 1) * window_share))
    if not isinstance(window_days, int) or window_days < 1:
        raise ValueError("window_days must be a whole number of days, at least 1")
    recent_start = max(dates) - timedelta(days=window_days - 1)
    previous_start = recent_start - timedelta(days=window_days)
    if previous_start < min(dates):
        raise ValueError(
            f"not enough history for a {window_days}-day window: the previous period would start {previous_start}, "
            f"before the first review ({min(dates)}). Use a shorter window."
        )
    rows = []
    for theme in themes:
        ids = _counted_ids(theme)
        if not ids:
            continue
        review_dates = [reviews_by_id[review_id].date for review_id in ids]
        recent = sum(1 for d in review_dates if d >= recent_start)
        previous = sum(1 for d in review_dates if previous_start <= d < recent_start)
        if recent >= EMERGING_MIN_REVIEWS and recent >= EMERGING_GROWTH * previous:
            rows.append((theme.name, theme.kind, recent, previous, min(review_dates).isoformat()))
    rows.sort(key=lambda row: (-row[2], row[0]))
    return _table(("theme", "kind", "recent_reviews", "previous_reviews", "first_seen"), rows, MAX_ROWS)


def anomalies(reviews_by_id: Mapping[str, Review]) -> Table:
    """Patterns that can point to fake or coordinated reviews:
    spike (a day with far more reviews than usual), buyer_burst (one buyer posting many reviews in one day)."""
    columns = ("anomaly", "date", "reviews", "review_ids")
    reviews = sorted(reviews_by_id.values(), key=lambda r: (r.date, r.id))
    if not reviews:
        return _table(columns, [], MAX_ROWS)
    rows = []

    per_day: dict[date, list[str]] = defaultdict(list)
    for review in reviews:
        per_day[review.date].append(review.id)
    average_per_day = len(reviews) / ((reviews[-1].date - reviews[0].date).days + 1)
    for day, ids in per_day.items():
        if len(ids) >= SPIKE_MIN_REVIEWS and len(ids) >= SPIKE_FACTOR * average_per_day:
            rows.append(("spike", day.isoformat(), len(ids), ";".join(ids)))

    per_buyer_day: dict[tuple[str, date], list[str]] = defaultdict(list)
    for review in reviews:
        if review.buyer_key:
            per_buyer_day[(review.buyer_key, review.date)].append(review.id)
    for (_, day), ids in per_buyer_day.items():
        if len(ids) >= BURST_MIN_REVIEWS:
            rows.append(("buyer_burst", day.isoformat(), len(ids), ";".join(ids)))

    order = {"spike": 0, "buyer_burst": 1}
    rows.sort(key=lambda row: (order[row[0]], -row[2], row[1], row[3]))
    return _table(columns, rows, MAX_ROWS)


# --- Patterns: is a theme more common in a group of reviews than in the other reviews? ----------------------
# Every cross-analysis finding has this shape: the group is another theme, a product, a period, a rating range or
# a buyer type. Code counts it, compares it with the other reviews (the baseline) and grades the evidence.

PATTERN_MIN_REVIEWS = 5  # PROVISIONAL (NOTES.md): a strong pattern has at least this many reviews behind it,
PATTERN_MIN_LIFT = 2.0  # is at least this many times more common in the group than in the other reviews,
PATTERN_MAX_CHANCE = 0.05  # and a gap this big would happen by chance less than this often.
GROUP_KINDS = ("theme", "product", "period", "rating", "buyer_type")


@dataclass(frozen=True)
class PatternStats:
    theme: str
    group_label: str  # e.g. "reviews mentioning Late delivery", "Hoodie reviews"
    support: int  # reviews in the group that mention the theme
    group_size: int
    others_size: int  # reviews outside the group
    rate_in: float  # share of the group's reviews that mention the theme
    rate_out: float  # share of the other reviews that mention the theme (the baseline)
    lift: float  # rate_in / rate_out; math.inf if the theme never appears outside the group
    chance: float  # probability of at least this support if the theme's reviews fell anywhere at random
    grade: str  # "strong", "possible" or "none" (not more common in the group at all)
    review_ids: tuple[str, ...]  # the supporting reviews


def _group_members(group: Any, themes: list[Theme], reviews_by_id: Mapping[str, Review]) -> tuple[set[str], str]:
    if not isinstance(group, Mapping) or group.get("kind") not in GROUP_KINDS:
        raise ValueError(f"the group's kind must be one of: {', '.join(GROUP_KINDS)}")
    kind, value = group["kind"], group.get("value")
    if kind == "theme":
        return _counted_ids(_find_theme(value, themes)), f"reviews mentioning {value}"
    if kind == "product":
        members = {r.id for r in reviews_by_id.values() if r.product == value}
        if not members:
            products = sorted({r.product for r in reviews_by_id.values() if r.product})
            raise ValueError(f"unknown product {value!r}; products are: {', '.join(products[:MAX_ROWS])}")
        return members, f"{value} reviews"
    if kind == "period":
        try:
            start, end = date.fromisoformat(group["start"]), date.fromisoformat(group["end"])
        except (TypeError, ValueError, KeyError):
            raise ValueError("a period group needs start and end as YYYY-MM-DD") from None
        return {r.id for r in reviews_by_id.values() if start <= r.date <= end}, f"reviews from {start} to {end}"
    if kind == "rating":
        low, _, high = str(value).partition("-")
        try:
            low_n, high_n = int(low), int(high or low)
        except ValueError:
            raise ValueError('a rating group needs a value like "1" or "4-5"') from None
        if not 1 <= low_n <= high_n <= 5:
            raise ValueError('a rating group needs a value like "1" or "4-5"')
        stars = f"{low_n}-star" if low_n == high_n else f"{low_n}–{high_n} star"  # a range reads "4–5 star"
        return {r.id for r in reviews_by_id.values() if low_n <= r.rating <= high_n}, f"{stars} reviews"
    if value not in ("returning", "one-time", "unknown"):
        raise ValueError('a buyer_type group needs "returning", "one-time" or "unknown"')
    return {i for i, kind_of in _buyer_types(reviews_by_id).items() if kind_of == value}, f"reviews by {value} buyers"


def _chance_at_least(support: int, total: int, with_theme: int, group_size: int) -> float:
    """Probability that a random group of this size holds at least `support` of the theme's reviews
    (one-sided exact test, hypergeometric): how easily the gap could be a coincidence."""
    top = min(with_theme, group_size)
    ways = sum(math.comb(with_theme, x) * math.comb(total - with_theme, group_size - x) for x in range(support, top + 1))
    return ways / math.comb(total, group_size)


def pattern_stats(theme_name: str, group: Any, themes: Iterable[Theme], reviews_by_id: Mapping[str, Review]) -> PatternStats:
    themes = list(themes)
    theme = _find_theme(theme_name, themes)
    if isinstance(group, Mapping) and group.get("kind") == "theme" and group.get("value") == theme_name:
        raise ValueError("a theme cannot be compared with itself")
    members, label = _group_members(group, themes, reviews_by_id)
    everyone = set(reviews_by_id)
    others = everyone - members
    if not members:
        raise ValueError(f"no reviews in the group ({label})")
    if not others:
        raise ValueError(f"the group ({label}) covers every review: nothing to compare with")
    with_theme = _counted_ids(theme) & everyone
    supporting = with_theme & members
    rate_in, rate_out = len(supporting) / len(members), len(with_theme & others) / len(others)
    lift = rate_in / rate_out if rate_out else (math.inf if supporting else 0.0)
    chance = _chance_at_least(len(supporting), len(everyone), len(with_theme), len(members))
    if lift <= 1:
        grade = "none"
    elif len(supporting) >= PATTERN_MIN_REVIEWS and lift >= PATTERN_MIN_LIFT and chance < PATTERN_MAX_CHANCE:
        grade = "strong"
    else:
        grade = "possible"
    return PatternStats(
        theme=theme_name, group_label=label, support=len(supporting), group_size=len(members),
        others_size=len(others), rate_in=rate_in, rate_out=rate_out, lift=lift, chance=chance, grade=grade,
        review_ids=tuple(sorted(supporting)),
    )


def check_pattern(theme_name: str, group: Any, themes: Iterable[Theme], reviews_by_id: Mapping[str, Review]) -> Table:
    """Tool for the agent: is this theme more common in this group than in the other reviews, and how strongly?"""
    p = pattern_stats(theme_name, group, themes, reviews_by_id)
    row = (p.theme, p.group_label, p.support, p.rate_in, p.rate_out, None if math.isinf(p.lift) else p.lift, p.chance, p.grade)
    columns = ("theme", "group", "support", "share_in_group", "share_in_others", "lift", "chance", "grade")
    return _table(columns, [row], MAX_ROWS)
