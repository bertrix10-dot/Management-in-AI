# Tests for converter.py: turning an uploaded CSV (any common layout) into reviews, in code (no AI).
from datetime import date

import pytest

from backend.converter import UploadError, convert_upload


def upload(text, filename="reviews.csv", encoding="utf-8"):
    return convert_upload(text.encode(encoding), filename)


def test_standard_columns():
    result = upload("id,product,buyer,date,rating,comment\nR1,Jacket,Ana Lopez,2026-08-02,2,Arrived late.\n")

    [review] = result.reviews
    assert (review.id, review.product, review.date, review.rating, review.comment) == ("R1", "Jacket", date(2026, 8, 2), 2, "Arrived late.")
    assert review.buyer_key == "B1", "buyer names are replaced by anonymous keys"
    assert result.skipped == []


@pytest.mark.parametrize("separator", [",", ";", "\t"])
def test_any_common_separator(separator):
    header = separator.join(["id", "product", "buyer", "date", "rating", "comment"])
    row = separator.join(["R1", "Jacket", "Ana", "2026-08-02", "2", "Late"])

    assert upload(f"{header}\n{row}\n").reviews[0].comment == "Late"


def test_common_column_names_are_recognised_ignoring_case():
    result = upload("Review ID;Product name;Author;Date;Stars;Review text\nR1;Jacket;Ana;2026-08-02;4;Warm.\n")

    review = result.reviews[0]
    assert (review.id, review.product, review.rating, review.comment) == ("R1", "Jacket", 4, "Warm.")


def test_ids_are_created_when_there_is_no_id_column():
    result = upload("date,stars,review\n2026-08-02,4,Warm.\n2026-08-03,1,Cold.\n")

    assert [r.id for r in result.reviews] == ["U1", "U2"]
    assert result.reviews[0].product == "" and result.reviews[0].buyer_key == "", "missing product and buyer stay unknown"


@pytest.mark.parametrize(
    "written, read",
    [
        ("02/08/2026", date(2026, 8, 2)),  # day/month/year: users are EU-based
        ("2.8.2026", date(2026, 8, 2)),
        ("02-08-26", date(2026, 8, 2)),
        ("2026-08-02", date(2026, 8, 2)),
        ("2026-08-02T10:15:00Z", date(2026, 8, 2)),
        ("02/08/2026 10:15", date(2026, 8, 2)),
    ],
)
def test_dates_are_read_day_first(written, read):
    assert upload(f"date,rating,comment\n{written},3,ok\n").reviews[0].date == read


def test_unreadable_rows_are_skipped_with_their_reason_and_the_rest_still_runs():
    result = upload(
        "id,buyer,date,rating,comment\n"
        "R1,Ana Lopez,2026-08-02,2,Late.\n"
        "R2,Ana Lopez,yesterday,2,Bad date.\n"
        "R3,Marco Rossi,2026-08-03,,No rating.\n"
        "R4,Marco Rossi,2026-08-03,7,Rating out of range.\n"
        "R1,Lea Park,2026-08-04,5,Same id again.\n"
        "R5,Lea Park,2026-08-05,4,\n"
    )

    assert [r.id for r in result.reviews] == ["R1", "R5"], "a rating-only review is kept"
    assert result.skipped == [
        {"row": 3, "reason": "the date could not be read"},
        {"row": 4, "reason": "the rating is missing"},
        {"row": 5, "reason": "the rating must be a whole number from 1 to 5"},
        {"row": 6, "reason": "the same review id appears earlier in the file"},
    ]
    assert not any(name in str(result.skipped) for name in ("Ana", "Lopez", "Marco", "Rossi", "Lea")), "no buyer names"


def test_ratings_written_in_common_ways():
    result = upload("date,rating,comment\n2026-08-02,4.0,a\n2026-08-02,\"4,0\",b\n2026-08-02,4/5,c\n2026-08-02,4 stars,d\n")

    assert [r.rating for r in result.reviews] == [4, 4, 4, 4]


def test_file_saved_by_older_excel_is_read():
    result = upload("date;rating;comment\n2026-08-02;5;Schöne Jacke, prima Qualität\n", encoding="cp1252")

    assert result.reviews[0].comment == "Schöne Jacke, prima Qualität"


@pytest.mark.parametrize("filename", ["photo.jpg", "report.pdf", "reviews.json", "reviews.xlsx"])
def test_only_csv_files_are_accepted(filename):
    with pytest.raises(UploadError, match="Only CSV files"):
        upload("date,rating,comment\n2026-08-02,5,ok\n", filename=filename)


def test_missing_required_column_is_explained():
    with pytest.raises(UploadError, match="rating") as error:
        upload("date,comment\n2026-08-02,ok\n")
    assert "stars" in str(error.value), "the message lists the names that work"


def test_file_with_no_readable_review_is_refused():
    with pytest.raises(UploadError, match="No review could be read"):
        upload("date,rating,comment\nyesterday,5,ok\n")
