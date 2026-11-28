# Tests for loader.py: reads review CSVs into Review records and hides buyer names.
from datetime import date

import pytest

from backend.loader import load_reviews

HEADER = "id,product,buyer,date,rating,comment\n"


def write_csv(tmp_path, body, header=HEADER, encoding="utf-8"):
    path = tmp_path / "reviews.csv"
    path.write_text(header + body, encoding=encoding)
    return path


def test_reads_all_columns(tmp_path):
    path = write_csv(tmp_path, 'R001,Winter jacket,Ana López,2026-03-14,2,"Arrived late, box crushed."\n')

    [review] = load_reviews(path)

    assert review.id == "R001"
    assert review.product == "Winter jacket"
    assert review.date == date(2026, 3, 14)
    assert review.rating == 2
    assert review.comment == "Arrived late, box crushed."


def test_buyer_names_are_replaced_by_anonymous_keys(tmp_path):
    path = write_csv(
        tmp_path,
        "R001,Jacket,Ana López,2026-03-14,2,x\n"
        "R002,Jacket,Marco Rossi,2026-03-15,5,y\n"
        "R003,Delivery, ana  lópez ,2026-04-02,1,z\n",
    )

    reviews = load_reviews(path)
    keys = [r.buyer_key for r in reviews]

    assert keys[0] == keys[2], "same buyer (ignoring case and spacing) gets the same key"
    assert keys[0] != keys[1], "different buyers get different keys"
    for review in reviews:
        assert not hasattr(review, "buyer")
        text = repr(review).lower()
        for name_part in ("ana", "lópez", "marco", "rossi"):
            assert name_part not in text


def test_empty_product_buyer_and_comment_are_allowed(tmp_path):
    path = write_csv(tmp_path, "R001,,,2026-03-14,3,\n")

    [review] = load_reviews(path)

    assert review.product == ""
    assert review.buyer_key == "", "unknown buyer gets an empty key, not a shared one"
    assert review.comment == ""


def test_reads_csv_saved_by_excel(tmp_path):
    path = write_csv(tmp_path, "R001,Jacket,Ana,2026-03-14,4,ok\n", encoding="utf-8-sig")

    [review] = load_reviews(path)

    assert review.id == "R001"


@pytest.mark.parametrize(
    "row, problem",
    [
        ("R001,Jacket,Ana,2026-03-14,6,x\n", "rating"),
        ("R001,Jacket,Ana,2026-03-14,good,x\n", "rating"),
        ("R001,Jacket,Ana,2026-03-14,²,x\n", "rating"),  # looks like a digit but is not a number
        ("R001,Jacket,Ana,14/03/2026,3,x\n", "date"),
        (",Jacket,Ana,2026-03-14,3,x\n", "id"),
    ],
)
def test_bad_row_is_rejected_with_its_line_number(tmp_path, row, problem):
    path = write_csv(tmp_path, row)

    with pytest.raises(ValueError, match=rf"line 2: .*{problem}") as error:
        load_reviews(path)
    assert "Ana" not in str(error.value), "error messages never show buyer names"


def test_duplicate_id_is_rejected(tmp_path):
    path = write_csv(tmp_path, "R001,Jacket,Ana,2026-03-14,3,x\nR001,Jacket,Marco,2026-03-15,4,y\n")

    with pytest.raises(ValueError, match=r"line 3: .*duplicate id"):
        load_reviews(path)


def test_missing_column_is_rejected(tmp_path):
    path = write_csv(tmp_path, "R001,Jacket,Ana,2026-03-14,x\n", header="id,product,buyer,date,comment\n")

    with pytest.raises(ValueError, match="missing column.*rating"):
        load_reviews(path)


def test_reads_semicolon_files_from_european_excel(tmp_path):
    # Excel with Spanish or other European settings separates columns with ";". A ";" inside a quoted
    # comment is part of the text.
    path = write_csv(
        tmp_path,
        'R001;Jacket;Ana;2026-03-14;2;"Late; and the box was crushed."\n',
        header="id;product;buyer;date;rating;comment\n",
        encoding="utf-8-sig",
    )

    [review] = load_reviews(path)

    assert (review.id, review.rating) == ("R001", 2)
    assert review.comment == "Late; and the box was crushed."


def test_stray_spaces_in_column_names_are_ignored(tmp_path):
    path = write_csv(tmp_path, "R001;Jacket;Ana;2026-03-14;2;ok\n", header="id;product;buyer;date;rating;comment \n")

    [review] = load_reviews(path)

    assert review.comment == "ok"
