# Tests for eval/compare_to_humans.py: recall of human-labelled themes (CLAUDE.md "Success").
import pytest

from backend.stats import ThemeStats
from backend.themes import Theme
from eval.compare_to_humans import HumanTheme, evaluate, load_human_themes, restrict, score
from tests.fakes import REVIEWS_CSV, PipelineModel


def human(name, *review_ids, kind="problem"):
    return HumanTheme(name=name, kind=kind, review_ids=frozenset(review_ids))


def tool(*review_ids, kind="problem"):
    ids = tuple(sorted(review_ids))
    return ThemeStats(
        theme=Theme(name="tool theme", kind=kind, observations=()),
        review_ids=ids,
        review_count=len(ids),
        average_rating=2.0,
        share=0.1,
    )


def test_found_when_one_tool_theme_cites_at_least_half():
    result = score([human("Late delivery", "R1", "R2", "R3", "R4")], [tool("R1", "R2", "R9")])

    assert result.recall == 1.0


def test_not_found_below_half():
    # 3 human ids: half is 1.5, so 1 cited id is not enough and 2 is.
    assert score([human("Late", "R1", "R2", "R3")], [tool("R1")]).recall == 0.0
    assert score([human("Late", "R1", "R2", "R3")], [tool("R1", "R2")]).recall == 1.0


def test_ids_spread_over_two_tool_themes_do_not_add_up():
    result = score([human("Late", "R1", "R2", "R3", "R4")], [tool("R1"), tool("R2")])

    assert result.recall == 0.0


def test_tool_theme_must_be_the_same_kind():
    result = score([human("Late", "R1", "R2")], [tool("R1", "R2", kind="strength")])

    assert result.recall == 0.0


def test_recall_lists_found_and_missed_and_checks_the_target():
    late, rude = human("Late", "R1", "R2"), human("Rude staff", "R5", "R6")
    result = score([late, rude], [tool("R1", "R2")])

    assert result.found == [late]
    assert result.missed == [rude]
    assert result.recall == 0.5
    assert not result.passed, "target is 80%"


def test_loads_themes_csv(tmp_path):
    path = tmp_path / "themes.csv"
    path.write_text("theme,type,review_ids\nLate delivery,problem,R1; R4 ;R17\nClear sizing,Strength,R2\n", encoding="utf-8")

    themes = load_human_themes(path)

    assert themes == [human("Late delivery", "R1", "R4", "R17"), human("Clear sizing", "R2", kind="strength")]


@pytest.mark.parametrize(
    "row, problem",
    [
        ("Late delivery,complaint,R1\n", "type"),
        ("Late delivery,problem,\n", "review_ids"),
        (",problem,R1\n", "theme"),
    ],
)
def test_bad_label_row_is_rejected_with_its_line_number(tmp_path, row, problem):
    path = tmp_path / "themes.csv"
    path.write_text("theme,type,review_ids\n" + row, encoding="utf-8")

    with pytest.raises(ValueError, match=rf"line 2: .*{problem}"):
        load_human_themes(path)


def test_loads_semicolon_themes_file(tmp_path):
    # Columns separated by ";", so the review ids inside the quoted column are separated by ";" too.
    path = tmp_path / "JACKETOWN_themes_VIEW.csv"
    path.write_text('theme;type;review_ids \nBad fit;problem;"R1;R4"\n', encoding="utf-8-sig")

    assert load_human_themes(path) == [human("Bad fit", "R1", "R4")]


# --- running the eval on a review file (with a fake model) ----------------------------------------


def test_restrict_keeps_only_sampled_reviews_and_drops_empty_themes():
    themes = [human("Late", "R1", "R2", "R9"), human("Rude", "R8")]

    assert restrict(themes, {"R1", "R2", "R3"}) == [human("Late", "R1", "R2")]


def test_evaluate_runs_the_pipeline_and_scores_recall(tmp_path):
    reviews = tmp_path / "SHOP_all_reviews_UNTAGGED.csv"
    reviews.write_text(REVIEWS_CSV, encoding="utf-8")
    labels = tmp_path / "SHOP_themes_VIEW.csv"
    labels.write_text("theme;type;review_ids\nLate delivery;problem;\"R1;R2\"\nFriendly staff;strength;R1\n", encoding="utf-8")

    result, analysis = evaluate(reviews, labels, client=PipelineModel())

    assert [h.name for h in result.found] == ["Late delivery"]  # the tool's "Delivery" theme cites R1 and R2
    assert [h.name for h in result.missed] == ["Friendly staff"]
    assert result.recall == 0.5
    assert len(analysis.reviews_by_id) == 2


def test_evaluate_on_a_repeatable_sample(tmp_path):
    reviews = tmp_path / "SHOP_all_reviews_UNTAGGED.csv"
    reviews.write_text(REVIEWS_CSV, encoding="utf-8")
    labels = tmp_path / "SHOP_themes_VIEW.csv"
    labels.write_text("theme;type;review_ids\nLate delivery;problem;\"R1;R2\"\n", encoding="utf-8")

    first = evaluate(reviews, labels, sample=1, client=PipelineModel())[1]
    second = evaluate(reviews, labels, sample=1, client=PipelineModel())[1]

    assert len(first.reviews_by_id) == 1
    assert first.reviews_by_id.keys() == second.reviews_by_id.keys(), "same sample every run"
