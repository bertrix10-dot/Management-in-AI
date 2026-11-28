# Scores the tool's themes against the human labels in data/human_labels/ (target: 80% recall on the
# <BUSINESS>_themes_VIEW.csv files). Later: also check the ledger's connections against <BUSINESS>_patterns_VIEW.csv.
#
# Run (calls the real model, so it costs money):  python -m eval.compare_to_humans JACKETOWN --sample 30
import argparse
import random
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from backend import llm
from backend.extract import Kind
from backend.loader import load_reviews, open_csv
from backend.pipeline import Analysis, analyze
from backend.stats import ThemeStats, rank_themes

TARGET_RECALL = 0.8
COLUMNS = ("theme", "type", "review_ids")
SAMPLE_SEED = 0  # the same sample every run, so results can be compared
DATA = Path(__file__).resolve().parent.parent / "data"


@dataclass(frozen=True)
class HumanTheme:
    name: str
    kind: Kind
    review_ids: frozenset[str]


@dataclass(frozen=True)
class RecallResult:
    found: list[HumanTheme]
    missed: list[HumanTheme]

    @property
    def recall(self) -> float:
        return len(self.found) / (len(self.found) + len(self.missed))

    @property
    def passed(self) -> bool:
        return self.recall >= TARGET_RECALL


def is_found(human: HumanTheme, tool_themes: Iterable[ThemeStats]) -> bool:
    """Found if ONE tool theme of the same kind cites at least half of the human theme's review ids."""
    return any(
        tool.theme.kind == human.kind and 2 * len(human.review_ids & set(tool.review_ids)) >= len(human.review_ids)
        for tool in tool_themes
    )


def score(human_themes: Iterable[HumanTheme], tool_themes: Iterable[ThemeStats]) -> RecallResult:
    human_themes, tool_themes = list(human_themes), list(tool_themes)
    if not human_themes:
        raise ValueError("no human themes to score against")
    found = [h for h in human_themes if is_found(h, tool_themes)]
    missed = [h for h in human_themes if h not in found]
    return RecallResult(found=found, missed=missed)


def load_human_themes(path: str | Path) -> list[HumanTheme]:
    """Read a themes file (theme, type, review_ids separated by ";"). Raises ValueError naming the bad line."""
    themes = []
    with open(path, newline="", encoding="utf-8-sig") as file:
        reader = open_csv(file)
        missing = [column for column in COLUMNS if column not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"missing column(s): {', '.join(missing)}")
        for row in reader:
            line = reader.line_num
            name = (row["theme"] or "").strip()
            kind = (row["type"] or "").strip().lower()
            review_ids = frozenset(i.strip() for i in (row["review_ids"] or "").split(";") if i.strip())
            if not name:
                raise ValueError(f"line {line}: theme is empty")
            if kind not in ("problem", "strength"):
                raise ValueError(f"line {line}: type must be 'problem' or 'strength', got {kind!r}")
            if not review_ids:
                raise ValueError(f"line {line}: review_ids is empty")
            themes.append(HumanTheme(name=name, kind=kind, review_ids=review_ids))
    return themes


def restrict(human_themes: Iterable[HumanTheme], review_ids: set[str]) -> list[HumanTheme]:
    """Human themes narrowed to the reviews that were analysed (for a sample); themes left with none are dropped."""
    narrowed = [HumanTheme(h.name, h.kind, h.review_ids & review_ids) for h in human_themes]
    return [h for h in narrowed if h.review_ids]


def evaluate(
    reviews_path: str | Path,
    themes_path: str | Path,
    *,
    sample: int | None = None,
    client: object = None,
    progress: Callable[[str], None] | None = None,
) -> tuple[RecallResult, Analysis]:
    """Run the whole pipeline on a review file (or a repeatable random sample of it) and score its themes."""
    reviews = load_reviews(reviews_path)
    if sample is not None and sample < len(reviews):
        # Random, not "the first N": the files are sorted by product. Fixed seed: same sample every run.
        reviews = random.Random(SAMPLE_SEED).sample(reviews, sample)
    analysis = analyze(reviews, client=client, progress=progress)
    ranking = rank_themes(analysis.themes, analysis.reviews_by_id)
    human_themes = restrict(load_human_themes(themes_path), set(analysis.reviews_by_id))
    return score(human_themes, ranking.problems + ranking.strengths), analysis


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score the tool against one business's human labels.")
    parser.add_argument("business", help="e.g. JACKETOWN: reads data/reviews/<business>_all_reviews_UNTAGGED.csv "
                        "and data/human_labels/<business>_themes_VIEW.csv")
    parser.add_argument("--sample", type=int, help="analyse only this many reviews, chosen at random (the same every run)")
    args = parser.parse_args(argv)
    load_dotenv()
    llm.reset_usage()
    try:
        result, analysis = evaluate(
            DATA / "reviews" / f"{args.business}_all_reviews_UNTAGGED.csv",
            DATA / "human_labels" / f"{args.business}_themes_VIEW.csv",
            sample=args.sample,
            progress=lambda message: print(message, flush=True),
        )
    except (llm.LLMError, ValueError, OSError) as error:
        print(f"Stopped: {error}")
        return 2
    total = len(result.found) + len(result.missed)
    print(f"\n{len(analysis.reviews_by_id)} reviews analysed, {len(analysis.themes)} themes found.")
    print(f"Recall: {result.recall:.0%} ({len(result.found)} of {total} human themes), "
          f"{'meets' if result.passed else 'below'} the {TARGET_RECALL:.0%} target.")
    print("Found:  " + "; ".join(h.name for h in result.found))
    print("Missed: " + "; ".join(h.name for h in result.missed))
    for model, usage in llm.USAGE.items():
        print(f"{model}: {usage['calls']} calls, {usage['input_tokens']} input tokens, {usage['output_tokens']} output tokens")
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
