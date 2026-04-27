from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple, List
from .utils import normalize

# Optional: rapidfuzz if installed.
try:
    from rapidfuzz import process, fuzz  # type: ignore
    _HAS_RAPIDFUZZ = True
except Exception:
    _HAS_RAPIDFUZZ = False

import difflib


@dataclass(frozen=True)
class Match:
    iri: str
    score: float
    matched_label: str
    method: str  # exact | fuzzy_difflib | fuzzy_rapidfuzz


def strip_instance_suffix(label: str) -> str:
    """
    Strip instance identifiers based on underscore convention.

    Rule:
      - Anything after the first '_' is treated as instance-level
        and ignored for ontology alignment.

    Examples:
      Forklift_1      -> Forklift
      Rack_R3         -> Rack
      Aisle_A         -> Aisle
      ShelfLevel_2    -> ShelfLevel
      Zone_Z-01       -> Zone

    Does NOT affect:
      Shelf Level 2
      Bin Level 3
    """
    if not label:
        return label

    if "_" in label:
        return label.split("_", 1)[0]

    return label


def singularize(label: str) -> str:
    """
    Naive singularization for ontology matching.
    Handles common English plurals.

    Examples:
      Boxes -> Box
      Bins  -> Bin
      Racks -> Rack
    """
    if not label:
        return label

    if label.endswith("ses"):
        return label[:-2]   # Boxes -> Box
    if label.endswith("ies"):
        return label[:-3] + "y"
    if label.endswith("s") and not label.endswith("ss"):
        return label[:-1]

    return label


def normalize_compound(label: str) -> str:
    """
    Preserve multi-word ontology-like compounds.
    Only strip when the last token is a generic material/object word.
    """
    if not label:
        return label

    tokens = label.split()
    if len(tokens) <= 1:
        return label

    # Keep known ontology-style compounds.
    if len(tokens) == 2:
        return label  # Shelf Level, Pallet Jack, Storage Area

    return label


def _difflib_best(key: str, choices: List[str]) -> Tuple[Optional[str], float]:
    """Return the best difflib match and score for a key."""
    if not choices:
        return None, 0.0

    best_label = None
    best_score = 0.0

    for c in choices:
        score = difflib.SequenceMatcher(None, key, c).ratio() * 100.0
        if score > best_score:
            best_score = score
            best_label = c

    return best_label, best_score


def best_label_match(
    raw_label: str,
    label_to_iri: Dict[str, object],
    aliases: Optional[Dict[str, str]] = None,
    min_score: float = 85.0,
) -> Optional[Match]:
    """
    Match a raw text label to an ontology label using:
    1. Instance suffix stripping
    2. Normalization
    3. Alias lookup (optional)
    4. Exact match
    5. Fuzzy match (rapidfuzz or difflib)

    Returns a Match object or None.
    """
    # Step 1: strip instance identifiers.
    label = strip_instance_suffix(raw_label)

    # Step 2: singularize.
    label = singularize(label)

    # Step 3: strip compound modifiers.
    label = normalize_compound(label)

    # Step 4: normalize.
    key = normalize(label)

    if not key:
        return None

    # Step 5: alias normalization (optional).
    if aliases and key in aliases:
        key = normalize(aliases[key])

    # Step 6: exact match.
    if key in label_to_iri:
        return Match(
            iri=str(label_to_iri[key]),
            score=100.0,
            matched_label=key,
            method="exact",
        )

    # Step 7: fuzzy match.
    choices = list(label_to_iri.keys())

    if _HAS_RAPIDFUZZ:
        result = process.extractOne(key, choices, scorer=fuzz.token_sort_ratio)
        if not result:
            return None

        matched_label, score, _ = result
        if score < min_score:
            return None

        return Match(
            iri=str(label_to_iri[matched_label]),
            score=float(score),
            matched_label=matched_label,
            method="fuzzy_rapidfuzz",
        )

    matched_label, score = _difflib_best(key, choices)
    if not matched_label or score < min_score:
        return None

    return Match(
        iri=str(label_to_iri[matched_label]),
        score=float(score),
        matched_label=matched_label,
        method="fuzzy_difflib",
    )
