from __future__ import annotations

import json
from pathlib import Path
from typing import Set, Tuple

from rdflib import Graph, URIRef, Literal
from rdflib.namespace import RDF, XSD

from shared.prefixes import TBOX_NS, ABOX_NS, ATTR_NS


# Base namespaces.
ILOG_NS = TBOX_NS
INST_NS = ABOX_NS


def build_kg1(
    run_dir: Path,
    output_file: str = "explicit_kg.ttl",
) -> None:
    """
    Build KG1 as a pure ABox (instance graph).

    Uses:
      - final_triples_valid_extended.json (object property assertions)
      - attributes_materialized.json      (datatype assertions)

    Guarantees:
      - ABox-only (no ontology/TBox axioms)
      - Uses only validated individuals
      - Explicit rdf:type assertions included
      - Attributes are ontology-agnostic
    """
    valid_path = run_dir / "final_triples_valid_extended.json"
    attr_path = run_dir / "attributes_materialized.json"

    if not valid_path.exists():
        raise FileNotFoundError("final_triples_valid_extended.json not found")

    # Load validated relational triples.
    data = json.loads(valid_path.read_text(encoding="utf-8"))
    triples = data.get("triples", [])

    if not triples:
        raise ValueError("No valid triples available for KG1 construction")

    # Load materialized attributes (optional).
    attributes = []
    if attr_path.exists():
        attr_data = json.loads(attr_path.read_text(encoding="utf-8"))
        attributes = attr_data.get("attributes", [])

    # Create empty graph (ABox-only).
    graph = Graph()

    # Explicit prefix bindings for clean TTL.
    graph.bind("ilog", ILOG_NS)
    graph.bind("ilog-attr", ATTR_NS)
    graph.bind("ilog-inst", INST_NS)
    graph.bind("rdf", RDF)
    graph.bind("xsd", XSD)

    # Track rdf:type assertions to avoid duplication.
    added_types: Set[Tuple[URIRef, URIRef, URIRef]] = set()

    # Add ABox assertions (relations + types).
    for t in triples:
        s_ind = t.get("subject_individual_iri")
        s_cls = t.get("subject_class_iri")
        p_iri = t.get("predicate_iri")
        o_ind = t.get("object_individual_iri")
        o_cls = t.get("object_class_iri")

        if not all([s_ind, s_cls, p_iri, o_ind, o_cls]):
            continue

        s = URIRef(s_ind)
        o = URIRef(o_ind)
        p = URIRef(p_iri)

        # rdf:type assertions.
        s_type = (s, RDF.type, URIRef(s_cls))
        if s_type not in added_types:
            graph.add(s_type)
            added_types.add(s_type)

        o_type = (o, RDF.type, URIRef(o_cls))
        if o_type not in added_types:
            graph.add(o_type)
            added_types.add(o_type)

        # Object property assertion.
        graph.add((s, p, o))

    # Add ABox assertions (attributes).
    for a in attributes:
        s_ind = a.get("subject_individual_iri")
        attr = a.get("attribute")
        value = a.get("value")
        dtype = a.get("datatype", "string")

        if not all([s_ind, attr, value]):
            continue

        s = URIRef(s_ind)

        # Attribute predicate in dedicated namespace.
        p = URIRef(f"{ATTR_NS}{attr}")

        # Datatype handling.
        if dtype == "number":
            lit = Literal(value, datatype=XSD.decimal)
        elif dtype == "boolean":
            lit = Literal(value, datatype=XSD.boolean)
        else:
            lit = Literal(value)

        graph.add((s, p, lit))

    # Serialize KG1 (ABox only).
    out_path = run_dir / output_file
    graph.serialize(destination=str(out_path), format="turtle")

    print("KG1 constructed (ABox-only)")
    print(f"  {out_path}")
