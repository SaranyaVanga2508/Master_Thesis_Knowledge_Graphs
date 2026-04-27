from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, Set

from rdflib import URIRef

from .ontology_index import OntologyIndex
from .matcher import best_label_match, Match
from .utils import normalize, mint_individual_name


@dataclass
class AlignmentResult:
    subject: str
    relation: str
    object: str
    original_relation: str

    status: str  # valid | invalid | needs_extension
    reason: Optional[str | List[str]]  # OK | SUBJECT_CLASS_NOT_FOUND | OBJECT_CLASS_NOT_FOUND |
    # PREDICATE_NOT_FOUND | DOMAIN_MISMATCH | RANGE_MISMATCH | DISJOINTNESS_VIOLATION
    confidence: float

    subject_class_iri: Optional[str]
    predicate_iri: Optional[str]
    object_class_iri: Optional[str]

    subject_individual_iri: Optional[str]
    object_individual_iri: Optional[str]

    method: Dict[str, str]

    resolution: Optional[str] = None
    subject_swapped: bool = False


# Domain and range compatibility helpers.
def _compatible_any(
    class_iri: Optional[str],
    allowed_set: Set[URIRef],
    index: OntologyIndex,
) -> bool:
    """Return True if class_iri matches any class in the allowed set."""
    if not allowed_set:
        return True
    if not class_iri:
        return False

    c = URIRef(class_iri)
    supers = index.superclasses.get(c, {c})
    return any(a in supers for a in allowed_set)


def _compatible_groups(
    class_iri: Optional[str],
    groups: List[Set[URIRef]],
    index: OntologyIndex,
) -> bool:
    """Return True if class_iri is compatible with all domain/range groups."""
    if not groups:
        return True
    return all(_compatible_any(class_iri, g, index) for g in groups)


def _domain_range_ok(
    s_cls: Optional[str],
    p_iri: str,
    o_cls: Optional[str],
    index: OntologyIndex,
) -> Tuple[bool, str]:
    """Check domain/range compatibility for a predicate."""
    p = URIRef(p_iri)
    dom = index.domains.get(p, [])
    ran = index.ranges.get(p, [])

    if dom and not _compatible_groups(s_cls, dom, index):
        return False, "DOMAIN_MISMATCH"
    if ran and not _compatible_groups(o_cls, ran, index):
        return False, "RANGE_MISMATCH"

    return True, "OK"


# Disjointness validation helper.
def _disjoint_violation(
    s_cls: Optional[str],
    o_cls: Optional[str],
    index: OntologyIndex,
) -> bool:
    """Return True if subject/object classes violate disjointness."""
    if not s_cls or not o_cls:
        return False

    s = URIRef(s_cls)
    o = URIRef(o_cls)

    s_supers = index.superclasses.get(s, {s})
    o_supers = index.superclasses.get(o, {o})

    for sc in s_supers:
        dis = index.disjoint_classes.get(sc, set())
        if any(oc in dis for oc in o_supers):
            return True

    return False


# Grounding confidence helper.
def grounding_confidence(
    subj_match: Optional[Match],
    pred_match: Optional[Match],
    obj_match: Optional[Match],
) -> float:
    """Compute a simple average confidence across subject/predicate/object matches."""
    s = subj_match.score if subj_match else 0.0
    p = pred_match.score if pred_match else 0.0
    o = obj_match.score if obj_match else 0.0
    return round((s + p + o) / 300.0, 3)


# Inverse predicate helpers.
def _looks_like_inverse(predicate: str) -> bool:
    """Heuristic check for passive or inverse predicate forms."""
    p = predicate.lower()
    return (
        (p.startswith("is") and p.endswith("by")) or
        p.endswith("edby") or
        p.endswith("by")
    )


def _inverse_base(predicate: str) -> str:
    """Normalize an inverse predicate label to its base form."""
    p = predicate
    pl = p.lower()

    if pl.startswith("is"):
        p = p[2:]
    if p.lower().endswith("by"):
        p = p[:-2]

    return normalize(p)


def _verb_stem(token: str) -> str:
    """Lightweight stemming for English verb forms."""
    t = token.lower()
    for suf in ("ing", "ed", "es", "s"):
        if t.endswith(suf) and len(t) > len(suf) + 2:
            return t[:-len(suf)]
    return t


def _local_name(iri: str) -> str:
    """Extract the local name from an IRI."""
    if "#" in iri:
        return iri.split("#")[-1]
    return iri.rsplit("/", 1)[-1]


def _resolve_inverse_predicate(
    subj_cls_iri: str,
    obj_cls_iri: str,
    predicate_label: str,
    index: OntologyIndex,
) -> Optional[str]:
    """Resolve an inverse predicate based on domain/range compatibility."""
    if not _looks_like_inverse(predicate_label):
        return None

    base = _inverse_base(predicate_label)
    if not base:
        return None

    base_stem = _verb_stem(base)

    s = URIRef(subj_cls_iri)
    o = URIRef(obj_cls_iri)

    s_supers = index.superclasses.get(s, {s})
    o_supers = index.superclasses.get(o, {o})

    for prop_iri, doms in index.domains.items():
        ranges = index.ranges.get(prop_iri, [])
        if not doms or not ranges:
            continue

        # Inverse domain-range check.
        if not (_compatible_groups(obj_cls_iri, doms, index) and _compatible_groups(subj_cls_iri, ranges, index)):
            continue

        prop_name = normalize(_local_name(str(prop_iri)))
        prop_stem = _verb_stem(prop_name)

        if prop_stem != base_stem:
            continue

        return str(prop_iri)

    return None


def align_triples(
    triples: List[dict],
    index: OntologyIndex,
    tbox_ns: str,
    abox_ns: str,
    class_aliases: Optional[Dict[str, str]] = None,
    prop_aliases: Optional[Dict[str, str]] = None,
    min_score_class: float = 85.0,
    mint_individuals: bool = True,
) -> List[AlignmentResult]:
    """Align extracted triples to ontology classes and properties."""
    class_aliases = {normalize(k): v for k, v in (class_aliases or {}).items()}
    prop_aliases = {normalize(k): v for k, v in (prop_aliases or {}).items()}

    entity_registry: Dict[str, str] = {}

    def get_or_create_individual(label: str) -> str:
        key = mint_individual_name(label)
        if key not in entity_registry:
            entity_registry[key] = f"{abox_ns}{key}"
        return entity_registry[key]

    results: List[AlignmentResult] = []

    for t in triples:
        s = t["subject"]
        r = t["relation"]
        o = t["object"]
        orig_r = t.get("original_relation", r)

        subj_match = best_label_match(s, index.classes_by_label, class_aliases, min_score_class)
        obj_match = best_label_match(o, index.classes_by_label, class_aliases, min_score_class)

        pred_key = normalize(r)
        if pred_key in prop_aliases:
            pred_key = normalize(prop_aliases[pred_key])

        pred_match: Optional[Match] = None
        swapped = False
        resolution = None

        pred_iri_ref = index.props_by_label.get(pred_key)

        # Predicate grounding: exact or inverse resolution.
        if pred_iri_ref:
            pred_match = Match(str(pred_iri_ref), 100.0, pred_key, "iri_exact")
        elif subj_match and obj_match:
            inv_iri = _resolve_inverse_predicate(subj_match.iri, obj_match.iri, r, index)
            if inv_iri:
                pred_match = Match(inv_iri, 90.0, r, "inverse_resolution")
                swapped = True
                resolution = "inverse_predicate"

        # Apply the swap immediately after inverse resolution.
        if swapped:
            s, o = o, s
            subj_match, obj_match = obj_match, subj_match

        method = {
            "subject": subj_match.method if subj_match else "none",
            "predicate": pred_match.method if pred_match else "none",
            "object": obj_match.method if obj_match else "none",
        }

        conf = grounding_confidence(subj_match, pred_match, obj_match)

        # Collect missing schema elements (after swap).
        missing_reasons: List[str] = []

        if not subj_match:
            missing_reasons.append(f"SUBJECT_CLASS_NOT_FOUND: {s}")

        if not obj_match:
            missing_reasons.append(f"OBJECT_CLASS_NOT_FOUND: {o}")

        # Only missing if neither exact nor inverse worked.
        if not pred_match:
            missing_reasons.append(f"PREDICATE_NOT_FOUND: {r}")

        if missing_reasons:
            results.append(
                AlignmentResult(
                    subject=s,
                    relation=r if not pred_match else _local_name(pred_match.iri),
                    object=o,
                    original_relation=orig_r,
                    status="needs_extension",
                    reason=missing_reasons,
                    confidence=conf,
                    subject_class_iri=subj_match.iri if subj_match else None,
                    predicate_iri=pred_match.iri if pred_match else None,
                    object_class_iri=obj_match.iri if obj_match else None,
                    subject_individual_iri=None,
                    object_individual_iri=None,
                    method=method,
                    resolution=resolution,
                    subject_swapped=swapped,
                )
            )
            continue

        # Domain/range and disjointness validation.
        ok, dr_reason = _domain_range_ok(subj_match.iri, pred_match.iri, obj_match.iri, index)
        if not ok or _disjoint_violation(subj_match.iri, obj_match.iri, index):
            results.append(
                AlignmentResult(
                    s,
                    _local_name(pred_match.iri),
                    o,
                    orig_r,
                    "invalid",
                    dr_reason,
                    0.0,
                    subj_match.iri,
                    pred_match.iri,
                    obj_match.iri,
                    None,
                    None,
                    method,
                    resolution,
                    swapped,
                )
            )
            continue

        s_ind = get_or_create_individual(s) if mint_individuals else None
        o_ind = get_or_create_individual(o) if mint_individuals else None

        results.append(
            AlignmentResult(
                s,
                _local_name(pred_match.iri),
                o,
                orig_r,
                "valid",
                "OK",
                conf,
                subj_match.iri,
                pred_match.iri,
                obj_match.iri,
                s_ind,
                o_ind,
                method,
                resolution,
                swapped,
            )
        )

    return results


def results_to_json(results: List[AlignmentResult]) -> List[dict]:
    """Serialize results to plain dicts for JSON output."""
    return [r.__dict__ for r in results]
