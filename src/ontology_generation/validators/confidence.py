from __future__ import annotations
from dataclasses import dataclass
from typing import Dict


@dataclass
class ScoreResult:
    name: str
    score: float
    explanation: str


def aggregate_scores(scores: Dict[str, ScoreResult]) -> float:
    """
    Compute the average of validator scores.
    Each score is in [0, 1]. If there are no scores, return 0.0.
    """
    if not scores:
        return 0.0
    return sum(s.score for s in scores.values()) / len(scores)
