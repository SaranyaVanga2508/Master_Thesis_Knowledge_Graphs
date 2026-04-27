from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List, Tuple, Any


Triple = Tuple[str, str, str]

STATUS_VALUES = {
    "available", "unavailable", "busy", "idle",
    "open", "closed", "empty", "full",
    "occupied", "free", "inactive", "active"
}

'''
COLOR_VALUES = {
    "red", "yellow", "brown", "black", "white",
    "blue", "green", "orange", "gray", "grey"
}
'''

MATERIAL_VALUES = {
    "wood", "brick", "metal", "plastic",
    "steel", "glass", "rubber"
}

POSITION_VALUES = {
    "front", "back", "left", "right",
    "top", "bottom", "side", "center"
}

GENERIC_PREDICATES = {"has", "is", "are", "was", "were"}


def looks_like_entity(obj: str) -> bool:
    """Detect entity-like identifiers (domain objects or locations)."""
    if not obj:
        return False

    obj_l = obj.lower().strip()

    # Instance identifiers: Forklift_1, Rack_R3, etc.
    if re.fullmatch(r"[a-zA-Z]+_\d+", obj):
        return True

    # Common intralogistics entity heads.
    if re.fullmatch(
        r"(rack|aisle|bin|zone|area|worker|robot|forklift|pallet|shelf|station|path|crate|door|wall|wheel|barrel|drum|line|warehouse)"
        r"[a-z0-9]*",
        obj_l,
    ):
        return True

    return False


def looks_like_value(obj: str) -> bool:
    """Detect literal or attribute-like values."""
    if not obj:
        return False

    obj_l = obj.lower().strip()

    # Qualitative vocabularies.
    # if obj_l in COLOR_VALUES:
    #     return True

    if obj_l in MATERIAL_VALUES:
        return True

    if obj_l in POSITION_VALUES:
        return True

    # States.
    if obj_l in STATUS_VALUES:
        return True

    # Coordinates.
    if re.fullmatch(
        r"\(\s*-?\d+(\.\d+)?\s*,\s*-?\d+(\.\d+)?(\s*,\s*-?\d+(\.\d+)?)?\s*\)",
        obj_l,
    ):
        return True

    # Numeric values with units.
    if re.search(r"\d+(\.\d+)?\s*(meter|meters|cm|mm|kg|%)", obj_l):
        return True

    # Standalone numeric literals.
    if re.fullmatch(r"\d+(\.\d+)?", obj_l):
        return True

    return False


def is_discourse_triple(s: str, p: str, o: str) -> bool:
    """
    Detect abstract or narrative statements that should not be
    materialized into the KG.
    """
    discourse_predicates = {
        "suggests",
        "represents",
        "describes",
        "illustrates",
        "depicts",
        "shows",
        "presents",
        "appears",
        "appearsToShow",
        "canBeSeen",
    }

    discourse_entities = {
        "scene",
        "background",
        "overall layout",
        "overall structure",
        "context",
        "surroundings",
        "environment",
    }

    p_norm = p.lower().replace(" ", "")
    s_norm = s.lower().strip()
    o_norm = o.lower().strip()

    if p_norm in discourse_predicates:
        return True

    if s_norm in discourse_entities or o_norm in discourse_entities:
        return True

    return False


def rewrite_attribute_predicate(p: str, o: str) -> str:
    """Rewrite generic predicates into semantic attribute predicates."""
    p_l = p.lower()
    o_l = o.lower()

    if o_l in STATUS_VALUES and p_l != "hasstatus":
        return "hasStatus"

    return p


def classify_triples(triples: List[Any]):
    """
    Classify canonical triples into:
      - relational_triples (entity -> entity)
      - attribute_facts (entity -> literal)
      - discourse_triples (ignored)
    """
    relational: List[Triple] = []
    attributes: List[Triple] = []
    discourse: List[Triple] = []

    for t in triples:
        if isinstance(t, dict):
            s = t.get("subject")
            p = t.get("relation")
            o = t.get("object")
        elif isinstance(t, (list, tuple)) and len(t) >= 3:
            s, p, o = t[0], t[1], t[2]
        else:
            continue

        if not (s and p and o):
            continue

        # Discourse (very narrow).
        if is_discourse_triple(s, p, o):
            discourse.append((s, p, o))
            continue

        # Attribute facts.
        if p.lower() in {"hasstatus", "hascolor", "haslabel"} or looks_like_value(o):
            attributes.append((s, rewrite_attribute_predicate(p, o), o))
            continue

        # Relational facts (default).
        relational.append((s, p, o))

    return relational, attributes, discourse


def run_fact_classification(run_dir: Path) -> None:
    """
    Classify canonical triples into:
      - relational_triples
      - attribute_facts
      - discourse_triples
    """
    canonical_file = run_dir / "triples_canonical.json"
    if not canonical_file.exists():
        raise FileNotFoundError("triples_canonical.json not found")

    data = json.loads(canonical_file.read_text(encoding="utf-8"))
    triples = data.get("triples", [])

    if not triples:
        raise ValueError("No triples found in triples_canonical.json")

    relational, attributes, discourse = classify_triples(triples)

    out = {
        "run_id": data.get("run_id"),
        "phase": "fact_classification",
        "relational_triples": relational,
        "attribute_facts": attributes,
        "discourse_triples": discourse,
        "relational_triples_count": len(relational),
        "attribute_facts_count": len(attributes),
        "discourse_triples_count": len(discourse),
        "triples_count": len(relational) + len(attributes) + len(discourse),
    }

    out_file = run_dir / "classified_triples.json"
    out_file.write_text(
        json.dumps(out, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print(
        "Fact classification completed "
        f"(relational={len(relational)}, "
        f"attributes={len(attributes)}, "
        f"discourse={len(discourse)})"
    )
