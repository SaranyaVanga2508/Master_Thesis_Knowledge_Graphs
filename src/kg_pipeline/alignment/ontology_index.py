from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Set, List

from rdflib import Graph, URIRef, BNode
from rdflib.namespace import RDF, RDFS, OWL
from rdflib.collection import Collection
from pathlib import Path

from .utils import normalize, local_name


@dataclass(frozen=True)
class OntologyIndex:
    graph: Graph
    classes_by_label: Dict[str, URIRef]
    props_by_label: Dict[str, URIRef]
    domains: Dict[URIRef, List[Set[URIRef]]]
    ranges: Dict[URIRef, List[Set[URIRef]]]
    superclasses: Dict[URIRef, Set[URIRef]]  # transitive closure
    disjoint_classes: Dict[URIRef, Set[URIRef]]  # owl:disjointWith


def _add_label(index: Dict[str, URIRef], label: str, iri: URIRef) -> None:
    """Add a label->IRI mapping if the label normalizes cleanly."""
    key = normalize(label)
    if not key:
        return
    index.setdefault(key, iri)


def _compute_superclass_closure(g: Graph) -> Dict[URIRef, Set[URIRef]]:
    """Compute transitive superclass closure for all classes."""
    parents: Dict[URIRef, Set[URIRef]] = {}
    for c, _, p in g.triples((None, RDFS.subClassOf, None)):
        if isinstance(c, URIRef) and isinstance(p, URIRef):
            parents.setdefault(c, set()).add(p)

    closure: Dict[URIRef, Set[URIRef]] = {}

    def dfs(c: URIRef, seen: Set[URIRef]) -> Set[URIRef]:
        if c in closure:
            return closure[c]
        out = {c}
        for p in parents.get(c, set()):
            if p in seen:
                continue
            out |= dfs(p, seen | {p})
        closure[c] = out
        return out

    for c in set(parents.keys()) | {
        x for x, _, _ in g.triples((None, RDF.type, OWL.Class))
        if isinstance(x, URIRef)
    }:
        dfs(c, {c})

    return closure


def build_ontology_index(ontology_path: str) -> OntologyIndex:
    """Build an index of classes, properties, and schema constraints."""
    g = Graph()
    path = Path(ontology_path).resolve()
    g.parse(path.as_uri(), format="turtle")

    classes_by_label: Dict[str, URIRef] = {}
    props_by_label: Dict[str, URIRef] = {}
    domains: Dict[URIRef, List[Set[URIRef]]] = {}
    ranges: Dict[URIRef, List[Set[URIRef]]] = {}
    disjoint_classes: Dict[URIRef, Set[URIRef]] = {}

    # Classes.
    class_candidates = set()

    for c in g.subjects(RDF.type, OWL.Class):
        if isinstance(c, URIRef):
            class_candidates.add(c)

    for c, _, p in g.triples((None, RDFS.subClassOf, None)):
        if isinstance(c, URIRef):
            class_candidates.add(c)
        if isinstance(p, URIRef):
            class_candidates.add(p)

    for c in class_candidates:
        _add_label(classes_by_label, local_name(str(c)), c)
        for lab in g.objects(c, RDFS.label):
            _add_label(classes_by_label, str(lab), c)

    # Object properties.
    prop_candidates = set()
    for p in g.subjects(RDF.type, OWL.ObjectProperty):
        if isinstance(p, URIRef):
            prop_candidates.add(p)

    for p in prop_candidates:
        _add_label(props_by_label, local_name(str(p)), p)
        for lab in g.objects(p, RDFS.label):
            _add_label(props_by_label, str(lab), p)

        def _expand_union(obj) -> Set[URIRef]:
            if isinstance(obj, URIRef):
                return {obj}
            if isinstance(obj, BNode):
                for u in g.objects(obj, OWL.unionOf):
                    if isinstance(u, BNode):
                        members = {m for m in Collection(g, u) if isinstance(m, URIRef)}
                        if members:
                            return members
            return set()

        dom_groups: List[Set[URIRef]] = []
        for d in g.objects(p, RDFS.domain):
            members = _expand_union(d)
            if members:
                dom_groups.append(members)
        domains[p] = dom_groups

        rng_groups: List[Set[URIRef]] = []
        for r in g.objects(p, RDFS.range):
            members = _expand_union(r)
            if members:
                rng_groups.append(members)
        ranges[p] = rng_groups

    # Disjoint classes.
    for c1, _, c2 in g.triples((None, OWL.disjointWith, None)):
        if isinstance(c1, URIRef) and isinstance(c2, URIRef):
            disjoint_classes.setdefault(c1, set()).add(c2)
            disjoint_classes.setdefault(c2, set()).add(c1)

    superclasses = _compute_superclass_closure(g)

    return OntologyIndex(
        graph=g,
        classes_by_label=classes_by_label,
        props_by_label=props_by_label,
        domains=domains,
        ranges=ranges,
        superclasses=superclasses,
        disjoint_classes=disjoint_classes,
    )
