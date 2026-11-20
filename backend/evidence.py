# Checks that every quote really appears in the review it cites.
# Word for word, ignoring only case, spacing and curly vs. straight quotes (CLAUDE.md rule 2).
import re
from collections.abc import Mapping

from backend.loader import Review

_QUOTE_STYLES = str.maketrans({"‘": "'", "’": "'", "‚": "'", "‛": "'", "“": '"', "”": '"', "„": '"', "‟": '"'})


def _normalize(text: str) -> str:
    return " ".join(text.translate(_QUOTE_STYLES).casefold().split())


def quote_matches(quote: str, text: str) -> bool:
    """True if the quote appears word for word in the text. Partial words and empty quotes never match."""
    needle = _normalize(quote)
    if not needle:
        return False
    # Whole words only: where the quote starts or ends with a letter or digit,
    # the text must not continue with one ("late" is not found in "chocolate").
    start = r"(?<!\w)" if needle[0].isalnum() else ""
    end = r"(?!\w)" if needle[-1].isalnum() else ""
    return re.search(start + re.escape(needle) + end, _normalize(text)) is not None


def check_quote(review_id: str, quote: str, reviews_by_id: Mapping[str, Review]) -> bool:
    """True if the cited review exists and contains the quote."""
    review = reviews_by_id.get(review_id)
    return review is not None and quote_matches(quote, review.comment)
