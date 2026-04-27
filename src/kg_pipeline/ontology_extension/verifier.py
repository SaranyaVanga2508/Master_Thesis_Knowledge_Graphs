from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Set, Tuple

from rdflib import Graph, URIRef, RDF, RDFS, OWL

from kg_pipeline.alignment.ontology_index import build_ontology_index
from kg_pipeline.alignment.aligner import align_triples, results_to_json
from .models import VerificationReport
from shared.prefixes import turtle_prefixes, ABOX_NS


@dataclass
class VerifyConfig:
    base_ns: str


def _parse_ttl_fragment(ttl_fragment: str, base_ns: str) -> Graph:
    """Parse a TTL fragment with required prefix context."""
    g = Graph()
    prefix_block = turtle_prefixes(base_ns)
    g.parse(data=prefix_block + "\n" + ttl_fragment, format="turtle")
    return g


def _collect_defined_iris(g: Graph) -> Set[str]:
    """Collect subject IRIs defined in the graph."""
    iris = set()
    for s in g.subjects(RDF.type, None):
        if isinstance(s, URIRef):
            iris.add(str(s))
    return iris


def _read_disjoint_pairs(ont: Graph) -> Set[Tuple[str, str]]:
    """Read owl:disjointWith pairs from the ontology graph."""
    pairs = set()
    for a, _, b in ont.triples((None, OWL.disjointWith, None)):
        if isinstance(a, URIRef) and isinstance(b, URIRef):
            pairs.add((str(a), str(b)))
            pairs.add((str(b), str(a)))
    return pairs


def _superclass_closure(ont: Graph, cls_iri: str) -> Set[str]:
    """Return the transitive superclass closure for a class IRI."""
    start = URIRef(cls_iri)
    seen = {str(start)}
    frontier = [start]

    while frontier:
        cur = frontier.pop()
        for sup in ont.objects(cur, RDFS.subClassOf):
            if isinstance(sup, URIRef):
                s = str(sup)
                if s not in seen:
                    seen.add(s)
                    frontier.append(sup)

    return seen


def normalize_to_class(label: str) -> str:
    """
    Convert instance labels like Forklift_1 -> Forklift.
    Used to ensure TBox-only verification.
    """
    return label.split("_")[0]


def verify_and_apply_extension(
    *,
    ontology_path: str,
    ttl_fragment: str,
    candidate_triple: Dict,
    base_ns: str,
    skip_revalidation: bool = False,
) -> VerificationReport:
    """
    Verify an ontology extension fragment without mutating files.

    Checks:
    1) TTL fragment parses
    2) No duplicate IRI conflicts
    3) No disjointness violations
    4) Superclass discipline
    5) Re-validation via ontology alignment
    """
    checks: Dict[str, str] = {}

    # Load ontology snapshot (base or working).
    ont = Graph()
    ont.parse(ontology_path, format="turtle")

    # 1) TTL parse.
    try:
        ext_g = _parse_ttl_fragment(ttl_fragment, base_ns)
        checks["ttl_parse"] = "ok"
    except Exception as e:
        return VerificationReport(
            status="rejected",
            reason=f"TTL_PARSE_ERROR: {e}",
            checks={"ttl_parse": "fail"},
        )

    # 2) Duplicate IRI check.
    new_iris = _collect_defined_iris(ext_g)
    existing_iris = _collect_defined_iris(ont)

    clashes = sorted(new_iris & existing_iris)
    if clashes:
        return VerificationReport(
            status="rejected",
            reason=f"IRI_ALREADY_EXISTS: {clashes[:5]}",
            checks={"iri_clash": "fail"},
        )

    checks["iri_clash"] = "ok"

    # 3) Merge graphs temporarily.
    merged = Graph()
    for t in ont:
        merged.add(t)
    for t in ext_g:
        merged.add(t)

    # 4) Disjointness check.
    disj = _read_disjoint_pairs(merged)
    violations = []

    for cls in ext_g.subjects(RDF.type, OWL.Class):
        if not isinstance(cls, URIRef):
            continue
        closure = _superclass_closure(merged, str(cls))
        for a in closure:
            for b in closure:
                if a != b and (a, b) in disj:
                    violations.append((str(cls), a, b))
                    break
            if violations:
                break

    if violations:
        return VerificationReport(
            status="rejected",
            reason=f"DISJOINTNESS_VIOLATION: {violations[0]}",
            checks={"disjointness": "fail"},
        )

    checks["disjointness"] = "ok"

    # 5) Superclass discipline.
    allowed_roots = {
        f"{base_ns}Actor",
        f"{base_ns}Location",
        f"{base_ns}PhysicalObject",
        f"{base_ns}MobileObject",
        f"{base_ns}Process",
        f"{base_ns}MiscConcept",
    }
    forbidden_roots = {f"{base_ns}DomainConcept"}

    for cls in ext_g.subjects(RDF.type, OWL.Class):
        if not isinstance(cls, URIRef):
            continue

        direct_supers = {
            str(o) for o in ext_g.objects(cls, RDFS.subClassOf)
            if isinstance(o, URIRef)
        }

        if direct_supers & forbidden_roots:
            return VerificationReport(
                status="rejected",
                reason=f"SUPERCLASS_VIOLATION: {cls} subclass of DomainConcept",
                checks={"superclass": "fail"},
            )

        if not (direct_supers & allowed_roots):
            return VerificationReport(
                status="rejected",
                reason=(
                    f"SUPERCLASS_VIOLATION: {cls} must be subclass of "
                    "Actor, Location, PhysicalObject, MobileObject, Process, or MiscConcept"
                ),
                checks={"superclass": "fail"},
            )

    checks["superclass"] = "ok"

    # 6) Re-validation via ontology alignment.
    if skip_revalidation:
        checks["revalidation"] = "skipped"
        return VerificationReport(status="approved", checks=checks)

    import tempfile, os

    fd, tmp_path = tempfile.mkstemp(suffix=".ttl")
    os.close(fd)

    try:
        merged.serialize(destination=tmp_path, format="turtle")

        idx = build_ontology_index(tmp_path)

        res = align_triples(
            triples=[{
                "subject": normalize_to_class(candidate_triple["subject"]),
                "relation": candidate_triple["relation"],
                "object": normalize_to_class(candidate_triple["object"]),
                "original_relation": candidate_triple.get(
                    "original_relation",
                    candidate_triple["relation"]
                ),
            }],
            index=idx,
            tbox_ns=base_ns,
            abox_ns=ABOX_NS,
            class_aliases={},
            prop_aliases={},
            mint_individuals=False,
        )

        aligned = results_to_json(res)[0]

        if aligned["status"] != "valid":
            return VerificationReport(
                status="rejected",
                reason=f"REVALIDATION_FAILED: {aligned['status']} ({aligned['reason']})",
                checks={"revalidation": "fail"},
            )

        checks["revalidation"] = "ok"

    finally:
        try:
            os.remove(tmp_path)
        except Exception:
            pass

    return VerificationReport(status="approved", checks=checks)


def revalidate_triple(
    *,
    ontology_path: str,
    candidate_triple: Dict,
    base_ns: str,
) -> VerificationReport:
    """Revalidate a triple against an ontology snapshot without applying extensions."""
    checks: Dict[str, str] = {}

    import tempfile, os

    fd, tmp_path = tempfile.mkstemp(suffix=".ttl")
    os.close(fd)

    try:
        # Serialize existing ontology to a temp file for alignment indexing.
        ont = Graph()
        ont.parse(ontology_path, format="turtle")
        ont.serialize(destination=tmp_path, format="turtle")

        idx = build_ontology_index(tmp_path)

        res = align_triples(
            triples=[{
                "subject": normalize_to_class(candidate_triple["subject"]),
                "relation": candidate_triple["relation"],
                "object": normalize_to_class(candidate_triple["object"]),
                "original_relation": candidate_triple.get(
                    "original_relation",
                    candidate_triple["relation"]
                ),
            }],
            index=idx,
            tbox_ns=base_ns,
            abox_ns=ABOX_NS,
            class_aliases={},
            prop_aliases={},
            mint_individuals=False,
        )

        aligned = results_to_json(res)[0]

        if aligned["status"] != "valid":
            return VerificationReport(
                status="rejected",
                reason=f"REVALIDATION_FAILED: {aligned['status']} ({aligned['reason']})",
                checks={"revalidation": "fail"},
            )

        checks["revalidation"] = "ok"
        return VerificationReport(status="approved", checks=checks)

    finally:
        try:
            os.remove(tmp_path)
        except Exception:
            pass
