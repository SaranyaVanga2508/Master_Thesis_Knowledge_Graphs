from __future__ import annotations
from pathlib import Path
from typing import Dict, Any, Tuple

from rdflib import Graph, RDF, RDFS, OWL, Namespace
from shared.prefixes import ILOG, TURTLE_PREFIXES


def _detect_subclass_cycles(g: Graph) -> bool:
    subclass_map = {}

    for child, _, parent in g.triples((None, RDFS.subClassOf, None)):
        subclass_map.setdefault(child, set()).add(parent)

    def dfs(node, path):
        if node in path:
            return True
        for parent in subclass_map.get(node, []):
            if dfs(parent, path | {node}):
                return True
        return False

    return any(dfs(cls, set()) for cls in subclass_map)


def _check_invalid_parent_assignments(g: Graph) -> Tuple[bool, str]:
    """Check whether classes are assigned to invalid parents."""
    invalid = []

    allowed_parents = {
        ILOG.Entity,
        ILOG.PhysicalObject,
        ILOG.MobileObject,
        ILOG.Actor,
        ILOG.Location,
        ILOG.Process,
    }

    for cls, _, parent in g.triples((None, RDFS.subClassOf, None)):
        if (
            parent not in allowed_parents
            and not str(parent).startswith(str(ILOG))
        ):
            invalid.append(f"{cls.split('#')[-1]} subClassOf {parent.split('#')[-1]}")

    if invalid:
        return False, "Invalid parent assignments: " + ", ".join(invalid)

    return True, ""


def _check_domain_range(g: Graph) -> Tuple[bool, str]:
    """Validate semantic correctness of domain/range definitions."""
    issues = []

    # Relations for which Location is allowed as domain.
    allowed_location_domain_properties = {
        "connectedTo",
        "adjacentTo",
        "partOf",
        "locatedIn",
    }

    for prop, _, domain in g.triples((None, RDFS.domain, None)):
        _, _, rng = next(g.triples((prop, RDFS.range, None)), (None, None, None))

        prop_name = prop.split("#")[-1]

        if domain is None or rng is None:
            issues.append(f"{prop_name} missing domain or range")
            continue

        # Domain and range must belong to the ilog namespace.
        if (
            not str(domain).startswith(str(ILOG))
            or not str(rng).startswith(str(ILOG))
        ):
            issues.append(f"{prop_name} has non-ilog domain or range")
            continue

        # Location may only be domain for spatial/structural relations.
        if domain == ILOG.Location and prop_name not in allowed_location_domain_properties:
            issues.append(
                f"{prop_name} uses Location as domain, "
                f"which is invalid for action-oriented relations"
            )

    if issues:
        return False, "; ".join(issues)

    return True, ""


def run_reasoner_check(seed_ontology_path: Path, module_ttl_path: Path) -> Dict[str, Any]:
    """
    Perform lightweight DL-style validation without an external reasoner.

    Checks:
    - TTL syntax correctness
    - subclass cycles
    - invalid parent assignments
    - domain-range consistency
    """
    g = Graph(identifier="urn:ilog:graph")

    # Load seed ontology.
    try:
        g.parse(location=str(seed_ontology_path.resolve()), format="turtle")
    except Exception as e:
        return {"passed": False, "details": f"Seed ontology parse error: {e}"}

    # Load module with injected prefix.
    try:
        text = TURTLE_PREFIXES + "\n" + module_ttl_path.read_text(encoding="utf-8")
        g.parse(data=text, format="turtle")
    except Exception as e:
        return {"passed": False, "details": f"Module TTL parse error: {e}"}

    # Subclass cycle check.
    if _detect_subclass_cycles(g):
        return {"passed": False, "details": "Subclass cycle detected in ontology module."}

    # Invalid parent check.
    ok, details = _check_invalid_parent_assignments(g)
    if not ok:
        return {"passed": False, "details": details}

    # Domain-range check.
    ok, details = _check_domain_range(g)
    if not ok:
        return {"passed": False, "details": details}

    return {"passed": True, "details": "Ontology module is syntactically and semantically valid."}
