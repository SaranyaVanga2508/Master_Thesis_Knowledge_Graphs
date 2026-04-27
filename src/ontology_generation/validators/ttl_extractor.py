from __future__ import annotations

from typing import List, Tuple, Dict
from pathlib import Path

from rdflib import Graph, RDF, RDFS, OWL, URIRef, BNode
from rdflib.collection import Collection
from shared.prefixes import TURTLE_PREFIXES


class TTLExtractor:
    """
    Utility class to extract structured information from a TTL ontology module.

    Used by validation components to derive ontology structure from OWL/Turtle.
    """

    def __init__(self, ttl_path: Path):
        self.ttl_path = ttl_path
        self.graph = Graph()

        ttl_text = ttl_path.read_text(encoding="utf-8")

        if "@prefix ilog:" not in ttl_text:
            ttl_text = TURTLE_PREFIXES + "\n" + ttl_text

        self.graph.parse(data=ttl_text, format="turtle")

    # Classes and taxonomy.
    def get_classes(self) -> List[str]:
        """Return all class local names."""
        return sorted(
            {
                str(cls).split("#")[-1]
                for cls in self.graph.subjects(RDF.type, OWL.Class)
                if isinstance(cls, URIRef)
            }
        )

    def get_subclass_pairs(self) -> List[Tuple[str, str]]:
        """
        Return (child, parent) subclass pairs.

        Only named class IRIs are considered as parents.
        Blank nodes and restrictions are ignored.
        """
        pairs: List[Tuple[str, str]] = []

        for child in self.graph.subjects(RDF.type, OWL.Class):
            if not isinstance(child, URIRef):
                continue

            child_name = str(child).split("#")[-1]

            for parent in self.graph.objects(child, RDFS.subClassOf):
                # Ignore restrictions / blank nodes
                if not isinstance(parent, URIRef):
                    continue

                parent_name = str(parent).split("#")[-1]
                pairs.append((child_name, parent_name))

        return pairs

    # Object properties.
    def get_object_properties(self) -> List[Dict[str, str]]:
        """
        Return object properties with domain, range, and comment.

        If multiple domains/ranges exist, they are joined with " | ".
        Union expressions (owl:unionOf) are expanded into their member classes.
        """
        props: List[Dict[str, str]] = []

        for prop in self.graph.subjects(RDF.type, OWL.ObjectProperty):
            if not isinstance(prop, URIRef):
                continue

            name = str(prop).split("#")[-1]

            domains: List[str] = []
            ranges: List[str] = []

            def _add_members(obj, out: List[str]) -> None:
                if isinstance(obj, URIRef):
                    out.append(str(obj).split("#")[-1])
                    return
                if isinstance(obj, BNode):
                    for list_node in self.graph.objects(obj, OWL.unionOf):
                        if not isinstance(list_node, BNode):
                            continue
                        for m in Collection(self.graph, list_node):
                            if isinstance(m, URIRef):
                                out.append(str(m).split("#")[-1])

            for d in self.graph.objects(prop, RDFS.domain):
                _add_members(d, domains)
            for r in self.graph.objects(prop, RDFS.range):
                _add_members(r, ranges)

            # de-duplicate while preserving order
            domains = list(dict.fromkeys(domains))
            ranges = list(dict.fromkeys(ranges))
            comments = list(self.graph.objects(prop, RDFS.comment))

            props.append(
                {
                    "name": name,
                    "domain": " | ".join(domains) if domains else "Unknown",
                    "range": " | ".join(ranges) if ranges else "Unknown",
                    "comment": str(comments[0]) if comments else "",
                }
            )

        return props

    # Debug and logging helpers.
    def summary(self) -> Dict[str, int]:
        """Return a small structural summary of the module."""
        return {
            "num_classes": len(self.get_classes()),
            "num_subclass_relations": len(self.get_subclass_pairs()),
            "num_object_properties": len(self.get_object_properties()),
        }
