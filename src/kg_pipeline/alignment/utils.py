from __future__ import annotations

import re
from typing import Any


def normalize(text: str) -> str:
    """Normalize labels for matching.

    - lowercase
    - treat underscores/hyphens as spaces
    - drop punctuation
    - collapse whitespace
    """
    if text is None:
        return ""
    t = str(text).strip().lower()
    t = re.sub(r"[_\-]+", " ", t)
    t = re.sub(r"[^\w\s]", " ", t)  # keep letters/digits/underscore as word chars
    t = re.sub(r"\s+", " ", t).strip()
    return t


def slugify(text: str) -> str:
    """Create a stable, URI-safe local identifier for ABox individuals.

    Deterministic:
    - normalize
    - spaces -> underscore
    - keep a-z, 0-9, underscore
    """
    t = normalize(text)
    t = re.sub(r"\s+", "_", t)
    t = re.sub(r"[^a-z0-9_]", "", t)
    return t or "entity"


def local_name(uri: str) -> str:
    """Extract local name from an IRI."""
    if "#" in uri:
        return uri.rsplit("#", 1)[-1]
    return uri.rstrip("/").rsplit("/", 1)[-1]


def safe_get(d: dict, key: str, default: Any = None) -> Any:
    """Return d[key] if present, otherwise default."""
    return d[key] if key in d else default

def mint_individual_name(label: str) -> str:
    """
    Create a canonical ABox individual local name.

    Rules:
    - Preserve UpperCamelCase
    - Preserve digits and underscores
    - Remove spaces and illegal characters
    """

    if not label:
        return "Entity"

    # Remove spaces
    name = label.replace(" ", "")

    # Keep only valid IRI characters
    name = re.sub(r"[^A-Za-z0-9_]", "", name)

    return name

