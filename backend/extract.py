# Per review: problems and strengths, each with the exact quote; "unsure" is an allowed answer.
# The model call itself comes later, through llm.py. For now: the shape of what extraction produces.
from dataclasses import dataclass
from typing import Literal

Kind = Literal["problem", "strength"]
# unsure: the extractor was not sure (its kind is only a guess); waiting for the vote in vote.py.
# verified: quote passed evidence.py; resolved_by_vote: was "unsure", all 3 voters agreed;
# flagged: shown on the page but not counted (quote never matched, or the vote split).
Status = Literal["unsure", "verified", "resolved_by_vote", "flagged"]
COUNTED_STATUSES = ("verified", "resolved_by_vote")


@dataclass(frozen=True)
class Observation:
    review_id: str
    kind: Kind
    topic: str  # short description in the model's words, e.g. "box arrived crushed"
    quote: str  # exact words from the review
    status: Status
