from pathlib import Path
from rdflib import Graph, RDF, RDFS, OWL, XSD, URIRef, BNode, Literal


SYSTEM_NAMESPACES = (
    str(RDF),
    str(RDFS),
    str(OWL),
    str(XSD),
)


def _is_system_resource(uri: URIRef) -> bool:
    """Return True if the URI belongs to RDF/RDFS/OWL/XSD vocabulary."""
    return any(str(uri).startswith(ns) for ns in SYSTEM_NAMESPACES)


def filter_inferred_graph(
    input_ttl: Path,
    output_ttl: Path,
) -> None:
    """
    Remove OWL-RL artefacts from a fully materialized graph.

    Keeps:
      - Individuals and inferred facts (ABox-level)
      - Named classes and properties (ilog)
      - Attribute assertions (ilog-attr)

    Removes:
      - Any triple with a literal subject (invalid RDF)
      - Any triple involving blank nodes (anonymous class expressions)
      - Reflexive owl:sameAs
      - Vocabulary self-axioms
      - RDF/RDFS/OWL/XSD infrastructure triples
    """
    g = Graph()
    g.parse(input_ttl, format="turtle")

    filtered = Graph()
    filtered.namespace_manager = g.namespace_manager

    for s, p, o in g:
        # Rule 0: subject must be a URI (never a literal).
        if not isinstance(s, URIRef):
            continue

        # Rule A: drop any triple with a blank node object.
        if isinstance(o, BNode):
            continue

        # Rule 1: drop reflexive sameAs.
        if p == OWL.sameAs and s == o:
            continue

        # Rule 2: drop trivial subclass/subproperty loops.
        if p in (RDFS.subClassOf, RDFS.subPropertyOf) and s == o:
            continue

        # Rule 3: drop pure vocabulary triples.
        if _is_system_resource(s):
            continue

        filtered.add((s, p, o))

    filtered.serialize(destination=str(output_ttl), format="turtle")
    print(f"[POSTPROCESS] Filtered KG written to {output_ttl.name}")
