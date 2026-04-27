from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List

from shared.llm_client import call_llm
from .prompts import EDC_CANONICALIZATION_PROMPT
from kg_pipeline.alignment.utils import normalize


# Persistent canonical relation registry.
KG_RUNS_DIR = Path("outputs") / "kg_runs"
SHARED_CACHE_DIR = KG_RUNS_DIR / "_shared"
SHARED_CACHE_DIR.mkdir(parents=True, exist_ok=True)
REGISTRY_PATH = SHARED_CACHE_DIR / "canonical_relation_registry.json"

GENERIC_PREDICATE_STOPLIST = {
    "is", "has", "are", "was", "were", "be", "being", "suggests"
}


def load_registry() -> Dict:
    """Load the canonical relation registry from disk, if it exists."""
    if REGISTRY_PATH.exists():
        return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    return {
        "schema_version": "1.2",
        "relations": {}
    }


def save_registry(registry: Dict) -> None:
    """Persist the canonical relation registry to disk."""
    REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
    REGISTRY_PATH.write_text(
        json.dumps(registry, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )


def _strip_code_fences(text: str) -> str:
    """Remove a surrounding markdown code fence if present."""
    t = text.strip()
    if t.startswith("```"):
        lines = t.splitlines()[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return t


def looks_like_value(label: str) -> bool:
    """Heuristic check for literal-like values (numbers, units, states)."""
    if not label:
        return False

    s = label.strip().lower()

    if s in {
        "available", "unavailable", "busy", "idle",
        "open", "closed", "empty", "full"
    }:
        return True

    if re.fullmatch(r"\d+(\.\d+)?", s):
        return True

    if re.search(r"\d+(\.\d+)?\s*(kg|g|t|mm|cm|m|meter|meters|%)\b", s):
        return True

    return False


def canonicalize_entity_surface(label: str) -> str:
    """
    Canonicalize entity identifiers while preserving explicit instance IDs.

    Examples:
      Rack R3        -> Rack_R3
      Shelf Level 2  -> ShelfLevel_2
      Aisle A        -> Aisle_A
      Forklift_1     -> Forklift_1
      Receiving Zone -> ReceivingZone
    """
    if not label:
        return label

    label = label.strip()

    if looks_like_value(label):
        return label

    # Already canonical.
    if re.fullmatch(r"[A-Za-z]+(?:[A-Za-z]+)*_[A-Za-z0-9]+", label):
        return label

    tokens = label.replace("-", " ").replace("_", " ").split()
    if not tokens:
        return label

    last = tokens[-1]
    instance_id = None

    if (
        re.fullmatch(r"\d+", last) or
        re.fullmatch(r"[A-Za-z]+\d+", last) or
        re.fullmatch(r"[A-Z]", last)
    ):
        instance_id = last
        tokens = tokens[:-1]

    base = "".join(t.capitalize() for t in tokens)
    return f"{base}_{instance_id}" if instance_id else base


def is_allowed_predicate(name: str) -> bool:
    """Return False for generic predicates that should be ignored."""
    if not name:
        return False
    if name.lower() in GENERIC_PREDICATE_STOPLIST:
        return False
    return True


def reconcile_predicate(rel: str, orig: str) -> str:
    """
    Restore original predicate casing if the LLM output differs
    only by surface form (old normalization logic).
    """
    if rel and orig and normalize(rel) == normalize(orig):
        return orig
    return rel


def run_canonicalization(run_dir: Path) -> None:
    """
    Canonicalization (ontology-agnostic):

    - preserves predicate surface forms from extraction
    - repairs LLM casing mistakes using normalization equivalence
    - canonicalizes entity identifiers
    - groups semantically equivalent predicates (LLM)
    - updates canonical relation registry
    """
    defined_file = run_dir / "triples_defined.json"
    if not defined_file.exists():
        raise FileNotFoundError("triples_defined.json not found")

    data = json.loads(defined_file.read_text(encoding="utf-8"))
    triples: List[Dict] = data.get("triples", [])
    if not triples:
        raise ValueError("No triples found in triples_defined.json")

    # Use definitions as the authoritative source for relation meaning.
    definition_map = {
        t["relation"]: t["relation_definition"]
        for t in triples
        if t.get("relation") and t.get("relation_definition")
    }

    canonicalization_input = [
        {
            "subject": t["subject"],
            "relation": t["relation"],
            "object": t["object"],
            "relation_definition": t["relation_definition"],
            "original_relation": t.get("original_relation", t["relation"]),
        }
        for t in triples
    ]

    registry = load_registry()

    prompt = (
        EDC_CANONICALIZATION_PROMPT
        + "\n\nEXISTING CANONICAL RELATIONS:\n"
        + json.dumps(registry["relations"], indent=2, ensure_ascii=False)
        + "\n\nINPUT:\n"
        + json.dumps(canonicalization_input, indent=2, ensure_ascii=False)
    )

    raw = _strip_code_fences(call_llm(prompt))
    canonical_triples: List[Dict] = json.loads(raw)

    cleaned: List[Dict] = []

    for t in canonical_triples:
        subj = canonicalize_entity_surface(t["subject"])
        obj = canonicalize_entity_surface(t["object"])

        rel = t["relation"]
        orig = t.get("original_relation", rel)

        # Restore original predicate if only the surface form differs.
        rel = reconcile_predicate(rel, orig)

        cleaned.append({
            "subject": subj,
            "relation": rel,
            "object": obj,
            "original_relation": orig,
        })

        # Registry update (controlled).
        if not is_allowed_predicate(rel):
            continue

        entry = registry["relations"].setdefault(
            rel, {"definition": "", "count": 0, "aliases": []}
        )

        entry["count"] += 1

        if orig != rel and orig not in entry["aliases"]:
            entry["aliases"].append(orig)

        if not entry["definition"]:
            entry["definition"] = definition_map.get(orig, "")

    save_registry(registry)

    out = {
        "run_id": run_dir.name,
        "phase": "canonicalization",
        "method": "EDC-Canonicalization (predicate-preserving)",
        "triples": cleaned,
        "triples_count": len(cleaned),
    }

    out_file = run_dir / "triples_canonical.json"
    out_file.write_text(
        json.dumps(out, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )

    print("Canonicalization complete")
    print(f"  - {out_file}")
    print(f"  - {REGISTRY_PATH}")
