from __future__ import annotations

from typing import Tuple


# Minimal, ontology-aligned keyword set
INTRALOGISTICS_KEYWORDS = {
    "warehouse",
    "storage",
    "pallet",
    "forklift",
    "rack",
    "shelf",
    "aisle",
    "bin",
    "box",
    "robot",
    "agv",
    "picking",
    "transport",
    "shipment",
    "loading",
    "unloading",
    "inventory",
    "zone",
}


def check_intralogistics_domain(text: str) -> Tuple[bool, float]:
    """
    Check whether the given scene description belongs to the intralogistics domain.

    Returns:
        (is_in_domain, confidence_score)

    The confidence score is a simple ratio of matched keywords.
    """
    if not text or not text.strip():
        return False, 0.0

    text_lc = text.lower()

    matches = [kw for kw in INTRALOGISTICS_KEYWORDS if kw in text_lc]

    if not matches:
        return False, 0.0

    confidence = len(matches) / len(INTRALOGISTICS_KEYWORDS)
    return True, round(confidence, 3)
