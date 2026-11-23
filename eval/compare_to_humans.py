# Scores the tool's themes against the human labels in data/human_labels/ (target: 80% recall on themes.csv).
# Later: also check the ledger's cross-theme connections against patterns.csv.
import csv
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from backend.extract import Kind
from backend.stats import ThemeStats

TARGET_RECALL = 0.8
COLUMNS = ("theme", "type", "review_ids")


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
    """Read themes.csv (theme, type, review_ids separated by ";"). Raises ValueError naming the bad line."""
    themes = []
    with open(path, newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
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
