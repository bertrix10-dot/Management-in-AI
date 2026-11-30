# Tests for the upload address in main.py, with the fake model: these tests never call the real model.
from fastapi.testclient import TestClient

from backend import main
from tests.fakes import REVIEWS_CSV, PipelineModel

client = TestClient(main.app)


def post(body, filename="reviews.csv"):
    return client.post(f"/api/analyze?filename={filename}", content=body)


def test_uploaded_csv_is_analysed_and_the_page_data_returned(monkeypatch):
    monkeypatch.setattr(main, "MODEL_CLIENT", PipelineModel())
    body = (REVIEWS_CSV + "R3,Jacket,Ana Lopez,someday,1,Bad date.\n").encode("utf-8")

    response = post(body)

    assert response.status_code == 200
    data = response.json()
    assert data["counts"] == {"reviews_analysed": 2, "reviews_skipped": 1}
    assert data["skipped"] == [{"row": 4, "reason": "the date could not be read"}]
    assert [p["theme"] for p in data["page"]["ranking"]["problems"]] == ["Delivery", "Damaged box"]
    assert "Ana" not in response.text and "Marco" not in response.text, "buyer names never reach the page"


def test_not_a_csv_gets_a_plain_message(monkeypatch):
    monkeypatch.setattr(main, "MODEL_CLIENT", PipelineModel())

    response = post(b"%PDF-1.7", filename="report.pdf")

    assert response.status_code == 400
    assert "Only CSV files" in response.json()["error"]


def test_too_big_a_file_is_refused(monkeypatch):
    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 10)

    response = post(REVIEWS_CSV.encode("utf-8"))

    assert response.status_code == 413
    assert "too big" in response.json()["error"]


def test_missing_api_key_is_explained(monkeypatch):
    monkeypatch.setattr(main, "MODEL_CLIENT", None)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    response = post(REVIEWS_CSV.encode("utf-8"))

    assert response.status_code == 503
    assert "OPENAI_API_KEY" in response.json()["error"]


def test_nothing_is_written_to_disk(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "MODEL_CLIENT", PipelineModel())
    monkeypatch.chdir(tmp_path)

    post(REVIEWS_CSV.encode("utf-8"))

    assert list(tmp_path.iterdir()) == [], "uploads are analysed in memory and never kept"
