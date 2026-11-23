# Resolves "unsure" items: 3 voters (same model, varied prompts, via llm.py); only a unanimous answer counts.
# The voter calls come later, through llm.py. For now: counting the votes and applying the result.
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from typing import Literal

from backend.extract import Kind, Observation

Answer = Literal["problem", "strength", "unsure"]
VOTERS = 3
REQUIRED_AGREEMENT = 3  # PROVISIONAL (NOTES.md): unanimous. Set to 2 to test a majority.


def tally(votes: Sequence[Answer], required: int = REQUIRED_AGREEMENT) -> Kind | None:
    """The answer at least `required` voters gave, or None.

    "unsure" never wins, and a missing vote (fewer than VOTERS answers) means no agreement.
    """
    if len(votes) != VOTERS:
        return None
    counts = Counter(vote for vote in votes if vote != "unsure")
    if not counts:
        return None
    answer, count = counts.most_common(1)[0]
    return answer if count >= required else None


def resolve(observation: Observation, votes: Sequence[Answer], required: int = REQUIRED_AGREEMENT) -> Observation:
    """Apply the vote: agreed -> counted with the agreed kind, marked resolved_by_vote; otherwise flagged."""
    if observation.status != "unsure":
        raise ValueError(f"only 'unsure' observations are voted on, got {observation.status!r}")
    agreed = tally(votes, required)
    if agreed is None:
        return replace(observation, status="flagged")
    return replace(observation, kind=agreed, status="resolved_by_vote")
