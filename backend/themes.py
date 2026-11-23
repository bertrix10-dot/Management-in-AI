# Groups similar problems and strengths from extract.py into recurring themes.
# The grouping itself comes later, through llm.py. For now: the shape of a theme.
from dataclasses import dataclass

from backend.extract import Kind, Observation


@dataclass(frozen=True)
class Theme:
    name: str
    kind: Kind  # a theme holds only problems or only strengths
    observations: tuple[Observation, ...]
