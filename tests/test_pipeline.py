# Tests for pipeline.py: the whole chain from a review file to the page data, with a fake model.
from backend.pipeline import analyze_file
from tests.fakes import REVIEWS_CSV, PipelineModel


def test_whole_chain_from_file_to_page(tmp_path):
    path = tmp_path / "reviews.csv"
    path.write_text(REVIEWS_CSV, encoding="utf-8")
    model = PipelineModel()
    progress = []

    analysis = analyze_file(path, client=model, progress=progress.append)

    # 2 extractions, 3 votes on the one unsure item, 1 grouping call (problems only), 1 report.
    assert model.steps == ["review_insights"] * 2 + ["vote"] * 3 + ["themes", "report"]
    assert [(o.review_id, o.kind, o.status) for o in analysis.observations] == [
        ("R1", "problem", "verified"),
        ("R1", "problem", "verified"),
        ("R2", "problem", "resolved_by_vote"),  # the sarcastic "Loved it": voters said problem
    ]
    assert [(t.name, [o.review_id for o in t.observations]) for t in analysis.themes] == [
        ("Delivery", ["R1", "R2"]),
        ("Damaged box", ["R1"]),
    ]
    page = analysis.page
    assert page["report"] == [{"type": "heading", "text": "Delivery comes first", "page": "issues"}]
    assert [(p["theme"], p["review_count"], p["resolved_by_vote"]) for p in page["ranking"]["problems"]] == [
        ("Delivery", 2, 1),
        ("Damaged box", 1, 0),
    ]
    assert "extracted 2 of 2 reviews" in progress


def test_buyer_names_never_reach_the_model(tmp_path):
    path = tmp_path / "reviews.csv"
    path.write_text(REVIEWS_CSV, encoding="utf-8")
    model = PipelineModel()
    sent = []
    original = model.create
    model.create = lambda **request: sent.append(str(request)) or original(**request)

    analyze_file(path, client=model)

    assert sent and not any(name in text for text in sent for name in ("Ana", "Lopez", "Marco", "Rossi"))
