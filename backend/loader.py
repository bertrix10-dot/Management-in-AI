# Reads review files from data/reviews/ into one format: id, product, buyer, date, rating, comment.
# Replaces each buyer name with an anonymous key; names never leave this module.
import csv
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

COLUMNS = ("id", "product", "buyer", "date", "rating", "comment")


@dataclass(frozen=True)
class Review:
    id: str
    product: str  # "" when unknown
    buyer_key: str  # anonymous key such as "B1"; "" when the buyer is unknown
    date: date
    rating: int  # 1 to 5
    comment: str  # "" when the buyer left only a rating


def open_csv(file) -> csv.DictReader:
    """A CSV reader for files with "," or ";" between columns (Excel uses ";" with Spanish and other European
    settings), detected from the header line. Stray spaces around column names are ignored."""
    header = file.readline()
    file.seek(0)
    reader = csv.DictReader(file, delimiter=";" if header.count(";") > header.count(",") else ",")
    if reader.fieldnames:
        reader.fieldnames = [name.strip() for name in reader.fieldnames]
    return reader


def load_reviews(path: str | Path) -> list[Review]:
    """Read one review CSV. Raises ValueError naming the line of the first bad row."""
    buyer_keys: dict[str, str] = {}
    seen_ids: set[str] = set()
    reviews = []

    # utf-8-sig also reads files saved by Excel, which start with a hidden marker.
    with open(path, newline="", encoding="utf-8-sig") as file:
        reader = open_csv(file)
        missing = [column for column in COLUMNS if column not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"missing column(s): {', '.join(missing)}")

        for row in reader:
            line = reader.line_num
            review_id = _text(row["id"])
            if not review_id:
                raise ValueError(f"line {line}: id is empty")
            if review_id in seen_ids:
                raise ValueError(f"line {line}: duplicate id {review_id!r}")
            seen_ids.add(review_id)

            reviews.append(
                Review(
                    id=review_id,
                    product=_text(row["product"]),
                    buyer_key=_buyer_key(row["buyer"], buyer_keys),
                    date=_parse_date(row["date"], line),
                    rating=_parse_rating(row["rating"], line),
                    comment=_text(row["comment"]),
                )
            )
    return reviews


def _text(value: str | None) -> str:
    return (value or "").strip()


def _buyer_key(name: str | None, keys: dict[str, str]) -> str:
    # Same name (ignoring case and extra spaces) -> same key. Keys are numbered,
    # not derived from the name, so the name cannot be recovered from the key.
    normalized = " ".join(_text(name).casefold().split())
    if not normalized:
        return ""
    if normalized not in keys:
        keys[normalized] = f"B{len(keys) + 1}"
    return keys[normalized]


def _parse_date(value: str | None, line: int) -> date:
    try:
        return datetime.strptime(_text(value), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"line {line}: date must be YYYY-MM-DD, got {_text(value)!r}") from None


def _parse_rating(value: str | None, line: int) -> int:
    text = _text(value)
    # isdecimal, not isdigit: isdigit accepts characters like "²" that int() cannot read.
    if text.isdecimal() and 1 <= int(text) <= 5:
        return int(text)
    raise ValueError(f"line {line}: rating must be a whole number from 1 to 5, got {text!r}")
