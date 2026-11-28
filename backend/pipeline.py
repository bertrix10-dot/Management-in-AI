# Runs the whole analysis for one review file:
# load -> extract (quotes checked, retries) -> vote on "unsure" items -> group into themes -> report agent -> ledger.
# Used by the web route and by eval/compare_to_humans.py.
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.extract import Observation, extract_review
from backend.loader import Review, load_reviews
from backend.recommend import write_report
from backend.themes import Theme, group_into_themes
from backend.vote import vote_all

PROGRESS_EVERY = 25  # reviews between progress messages during extraction


@dataclass(frozen=True)
class Analysis:
    reviews_by_id: dict[str, Review]
    observations: list[Observation]  # after the vote: verified, resolved_by_vote or flagged
    themes: list[Theme]
    page: dict[str, Any]  # what the ledger page shows (ledger.build_ledger)


def analyze(reviews: Sequence[Review], *, client: Any = None, progress: Callable[[str], None] | None = None) -> Analysis:
    """Stops with llm.LLMError if a model call fails (except a voter's, which counts as a missing vote)."""
    say = progress or (lambda message: None)
    reviews_by_id = {review.id: review for review in reviews}
    observations: list[Observation] = []
    for done, review in enumerate(reviews, 1):
        observations += extract_review(review, client=client)
        if done % PROGRESS_EVERY == 0 or done == len(reviews):
            say(f"extracted {done} of {len(reviews)} reviews")
    say(f"voting on {sum(o.status == 'unsure' for o in observations)} unsure items")
    observations = vote_all(observations, reviews_by_id, client=client)
    # All items are grouped, flagged ones too: they never count, but the tools need to know something was
    # extracted from those reviews (a review whose items were all flagged is not "silent").
    say(f"grouping {len(observations)} items into themes")
    themes = group_into_themes(observations, client=client)
    say(f"writing the report on {len(themes)} themes")
    page = write_report(themes, reviews_by_id, client=client)
    return Analysis(reviews_by_id=reviews_by_id, observations=observations, themes=themes, page=page)


def analyze_file(path: str | Path, **options: Any) -> Analysis:
    return analyze(load_reviews(path), **options)
