from __future__ import annotations

import json
from pathlib import Path
from typing import Optional, Dict, Any


class PredicateReuseCache:
    """
    Persistent cache for predicate reuse decisions (f4').

    Stores reuse decisions for extracted predicates to avoid repeat LLM calls.
    """

    def __init__(self, path: Path):
        """Create a cache bound to the given path."""
        self.path = path
        self._cache: Dict[str, Dict[str, Any]] = {}

        if self.path.exists():
            self._cache = json.loads(
                self.path.read_text(encoding="utf-8")
            )

    def get(self, predicate: str) -> Optional[Dict[str, Any]]:
        """Return cached reuse decision for a predicate, if present."""
        return self._cache.get(predicate)

    def set(self, predicate: str, decision: Dict[str, Any]) -> None:
        """Store a reuse decision for a predicate."""
        # Do not store transient fields.
        clean = decision.copy()
        clean.pop("id", None)
        clean.pop("predicate", None)

        self._cache[predicate] = clean

    def save(self) -> None:
        """Persist cache to disk."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self._cache, indent=2, ensure_ascii=False),
            encoding="utf-8"
        )
