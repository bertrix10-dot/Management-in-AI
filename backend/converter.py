# Turns an uploaded CSV, in any common layout, into reviews (id, product, buyer, date, rating, comment), in code:
# no AI. Rows that cannot be read are skipped and listed with their line and reason; the rest still runs.
# Uploads are read in memory and never written to disk (CLAUDE.md). Buyer names become anonymous keys, as in loader.py.
import csv
import io
import re
from dataclasses import dataclass
from datetime import date

from backend.loader import Review, buyer_key

# Column names that work for each field (compared ignoring capitals, spaces and underscores).
COLUMN_NAMES: dict[str, tuple[str, ...]] = {
    "id": ("id", "review id", "reviewid"),
    "product": ("product", "product name", "item", "service"),
    "buyer": ("buyer", "buyer name", "name", "author", "customer", "reviewer", "user"),
    "date": ("date", "review date", "created", "created at", "time"),
    "rating": ("rating", "stars", "score", "rating (1-5)"),
    "comment": ("comment", "comments", "review", "text", "review text", "body", "content"),
}
REQUIRED = ("date", "rating", "comment")

_ISO_DATE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:[T\s]|$)")
_DAY_FIRST_DATE = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}|\d{2})(?:\s|$)")  # EU users: day/month/year
_RATING = re.compile(r"^([1-5])(?:[.,]0+)?(?:\s*/\s*5)?(?:\s*stars?)?$", re.IGNORECASE)


class UploadError(Exception):
    """The whole file cannot be used. The message is plain English, for the page."""


@dataclass(frozen=True)
class Upload:
    reviews: list[Review]
    skipped: list[dict]  # {"row": line number in the file, "reason": plain English}; never buyer names


def _key(name: str) -> str:
    return " ".join(name.replace("_", " ").casefold().split())


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # files saved by older versions of Excel


def _parse_date(text: str) -> date | None:
    iso, day_first = _ISO_DATE.match(text), _DAY_FIRST_DATE.match(text)
    try:
        if iso:
            return date(int(iso[1]), int(iso[2]), int(iso[3]))
        if day_first:
            year = int(day_first[3])
            return date(year + 2000 if year < 100 else year, int(day_first[2]), int(day_first[1]))
    except ValueError:
        return None
    return None


def _parse_rating(text: str) -> int | None:
    match = _RATING.match(text)
    return int(match[1]) if match else None


def convert_upload(data: bytes, filename: str) -> Upload:
    """Raises UploadError if the file as a whole cannot be used."""
    if not filename.casefold().endswith(".csv"):
        raise UploadError(
            "Only CSV files can be analysed. In Excel or Google Sheets, save or download the reviews as CSV, "
            "then upload that file."
        )
    text = _decode(data)
    header_line = text.split("\n", 1)[0]
    separator = max((",", ";", "\t"), key=header_line.count)
    reader = csv.reader(io.StringIO(text), delimiter=separator)
    header = next(reader, None)
    if not header:
        raise UploadError("The file is empty.")
    columns: dict[str, int] = {}
    for index, name in enumerate(header):
        for field_name, names in COLUMN_NAMES.items():
            if _key(name) in names and field_name not in columns:
                columns[field_name] = index
    missing = [name for name in REQUIRED if name not in columns]
    if missing:
        raise UploadError(
            f"The file has no column for: {', '.join(missing)}. Column names that work: "
            + "; ".join(f"{name}: {', '.join(COLUMN_NAMES[name])}" for name in missing)
            + "."
        )

    reviews, skipped, seen, keys = [], [], set(), {}
    for row in reader:
        if not any(cell.strip() for cell in row):
            continue

        def cell(name: str) -> str:
            index = columns.get(name)
            return row[index].strip() if index is not None and index < len(row) else ""

        line = reader.line_num
        review_id = cell("id") or f"U{len(reviews) + len(skipped) + 1}"
        day = _parse_date(cell("date"))
        rating = _parse_rating(cell("rating")) if cell("rating") else None
        if review_id in seen:
            reason = "the same review id appears earlier in the file"
        elif day is None:
            reason = "the date could not be read"
        elif not cell("rating"):
            reason = "the rating is missing"
        elif rating is None:
            reason = "the rating must be a whole number from 1 to 5"
        else:
            seen.add(review_id)
            reviews.append(
                Review(id=review_id, product=cell("product"), buyer_key=buyer_key(cell("buyer"), keys), date=day,
                       rating=rating, comment=cell("comment"))
            )
            continue
        skipped.append({"row": line, "reason": reason})

    if not reviews:
        raise UploadError(
            "No review could be read from the file. Each row needs a date (for example 02/08/2026) and a rating "
            "from 1 to 5."
        )
    return Upload(reviews=reviews, skipped=skipped)
