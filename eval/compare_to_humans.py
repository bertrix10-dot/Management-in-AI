# Test A: scores the tool's themes against the human labels in data/human_labels/, one product at a time
# (target: 80% recall). Each <BUSINESS>_<product>_themes.csv covers one product's reviews. The old
# <BUSINESS>_themes_VIEW.csv files were deleted on 2026-11-30; a file named like that is never used. Later: also score patterns (<BUSINESS>_<product>_patterns.csv).
#
# Run (calls the real model, so it costs money):  python -m eval.compare_to_humans JACKETOWN [--product polo] [--sample N]
import argparse
import random
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from backend import llm
from backend.extract import Kind
from backend.loader import Review, load_reviews, open_csv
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


def labelled_product(human_themes: Iterable[HumanTheme], reviews: Iterable[Review]) -> str | None:
    """The product whose reviews a label file covers, or None if its reviews span several products."""
    labelled = {i for h in human_themes for i in h.review_ids}
    products = {r.product for r in reviews if r.id in labelled}
    return products.pop() if len(products) == 1 else None


def evaluate(
    reviews_path: str | Path,
    themes_path: str | Path,
    *,
    product: str | None = None,
    sample: int | None = None,
    client: object = None,
    progress: Callable[[str], None] | None = None,
) -> tuple[RecallResult, Analysis]:
    """Run the whole pipeline on a review file (only one product's reviews, if given; or a repeatable random
    sample) and score its themes against the human labels."""
    reviews = load_reviews(reviews_path)
    if product is not None:
        reviews = [r for r in reviews if r.product == product]
        if not reviews:
            raise ValueError(f"no reviews of product {product!r} in {reviews_path}")
    if sample is not None and sample < len(reviews):
        # Random, not "the first N": the files are sorted by product. Fixed seed: same sample every run.
        reviews = random.Random(SAMPLE_SEED).sample(reviews, sample)
    analysis = analyze(reviews, client=client, progress=progress)
    ranking = rank_themes(analysis.themes, analysis.reviews_by_id)
    human_themes = restrict(load_human_themes(themes_path), set(analysis.reviews_by_id))
    return score(human_themes, ranking.problems + ranking.strengths), analysis


def main(argv: list[str] | None = None, client: object = None) -> int:
    """Test A: one recall score per product. Each product label file (<business>_<product>_themes.csv) covers one
    product; that product's reviews are analysed on their own and scored against it. The outdated
    <business>_themes_VIEW.csv files are not used. Only tests pass a client (a fake model)."""
    parser = argparse.ArgumentParser(description="Score the tool against a business's human labels, one product at a time.")
    parser.add_argument("business", help="e.g. JACKETOWN: reads data/reviews/<business>_*.csv "
                        "and every data/human_labels/<business>_<product>_themes.csv")
    parser.add_argument("--product", help="only this label file's product, e.g. polo (from JACKETOWN_polo_themes.csv)")
    parser.add_argument("--sample", type=int, help="analyse only this many reviews per product, chosen at random (the same every run)")
    args = parser.parse_args(argv)
    load_dotenv()
    llm.reset_usage()

    review_files = sorted((DATA / "reviews").glob(f"{args.business}_*.csv"))
    if len(review_files) != 1:
        print(f"Stopped: expected one review file data/reviews/{args.business}_*.csv, found {len(review_files)}")
        return 2
    label_files = sorted((DATA / "human_labels").glob(f"{args.business}_*_themes.csv"))
    if args.product:
        label_files = [path for path in label_files if path.name == f"{args.business}_{args.product}_themes.csv"]
    if not label_files:
        print(f"Stopped: no label file data/human_labels/{args.business}_{args.product or '<product>'}_themes.csv")
        return 2

    scores = []
    try:
        all_reviews = load_reviews(review_files[0])
        for label_file in label_files:
            name = label_file.name[len(args.business) + 1 : -len("_themes.csv")]
            product = labelled_product(load_human_themes(label_file), all_reviews)
            if product is None:
                print(f"Stopped: {label_file.name} labels reviews of more than one product")
                return 2
            print(f"\n== {args.business} {name} ({product})", flush=True)
            result, analysis = evaluate(
                review_files[0], label_file, product=product, sample=args.sample, client=client,
                progress=lambda message: print(message, flush=True),
            )
            scores.append((name, product, result, analysis))
    except (llm.LLMError, ValueError, OSError) as error:
        print(f"Stopped: {error}")
        return 2

    print("\nTest A, one score per product:")
    for name, product, result, analysis in scores:
        total = len(result.found) + len(result.missed)
        print(f"{args.business} {name} ({product}): recall {result.recall:.0%} ({len(result.found)} of {total} human themes), "
              f"{'meets' if result.passed else 'below'} the {TARGET_RECALL:.0%} target; "
              f"{len(analysis.reviews_by_id)} reviews, {len(analysis.themes)} tool themes")
        print("  Found:  " + "; ".join(h.name for h in result.found))
        print("  Missed: " + "; ".join(h.name for h in result.missed))
    for model, usage in llm.USAGE.items():
        print(f"{model}: {usage['calls']} calls, {usage['input_tokens']} input tokens, {usage['output_tokens']} output tokens")
    return 0 if all(result.passed for _, _, result, _ in scores) else 1


if __name__ == "__main__":
    raise SystemExit(main())
