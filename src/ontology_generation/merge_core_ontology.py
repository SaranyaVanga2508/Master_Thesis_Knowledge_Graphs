from __future__ import annotations
from pathlib import Path
from rdflib import Graph, RDF, RDFS, OWL, Literal, URIRef, BNode
from rdflib.collection import Collection
from shared.prefixes import TURTLE_PREFIXES


def deduplicate_comments(graph: Graph):
    """
    Ensure each owl:Class and owl:ObjectProperty has at most one rdfs:comment.
    Keeps the first encountered comment.
    """

    # Remove duplicate comments on classes.
    for cls in graph.subjects(RDF.type, OWL.Class):
        comments = list(graph.objects(cls, RDFS.comment))
        if len(comments) > 1:
            for extra in comments[1:]:
                graph.remove((cls, RDFS.comment, extra))

    # Remove duplicate comments on object properties.
    for prop in graph.subjects(RDF.type, OWL.ObjectProperty):
        comments = list(graph.objects(prop, RDFS.comment))
        if len(comments) > 1:
            for extra in comments[1:]:
                graph.remove((prop, RDFS.comment, extra))


def normalize_domains_ranges_to_union(graph: Graph) -> None:
    """
    If an object property has multiple rdfs:domain or rdfs:range statements,
    rewrite them into a single owl:unionOf class expression.

    Only rewrites when all domain/range objects are named classes or
    owl:unionOf class expressions. Other class expressions are left untouched.
    """

    def _members_from_obj(obj) -> tuple[set[URIRef], bool]:
        if isinstance(obj, URIRef):
            return {obj}, True
        if isinstance(obj, BNode):
            members: set[URIRef] = set()
            union_nodes = list(graph.objects(obj, OWL.unionOf))
            if not union_nodes:
                return set(), False
            for list_node in union_nodes:
                if not isinstance(list_node, BNode):
                    return set(), False
                for m in Collection(graph, list_node):
                    if not isinstance(m, URIRef):
                        return set(), False
                    members.add(m)
            return members, True
        return set(), False

    def _remove_rdf_list(list_node: BNode) -> None:
        node = list_node
        while isinstance(node, BNode):
            first = graph.value(node, RDF.first)
            rest = graph.value(node, RDF.rest)
            if first is not None:
                graph.remove((node, RDF.first, first))
            if rest is not None:
                graph.remove((node, RDF.rest, rest))
            for s, p, o in list(graph.triples((node, None, None))):
                graph.remove((s, p, o))
            if rest is None or rest == RDF.nil:
                break
            node = rest

    def _remove_union_bnode(obj: BNode) -> None:
        for list_node in list(graph.objects(obj, OWL.unionOf)):
            if isinstance(list_node, BNode):
                _remove_rdf_list(list_node)
            graph.remove((obj, OWL.unionOf, list_node))
        graph.remove((obj, RDF.type, OWL.Class))
        for s, p, o in list(graph.triples((obj, None, None))):
            graph.remove((s, p, o))

    for prop in graph.subjects(RDF.type, OWL.ObjectProperty):
        for pred in (RDFS.domain, RDFS.range):
            objs = list(graph.objects(prop, pred))
            if len(objs) <= 1:
                continue

            members: set[URIRef] = set()
            safe = True
            for obj in objs:
                m, ok = _members_from_obj(obj)
                if not ok:
                    safe = False
                    break
                members |= m

            if not safe or not members:
                continue

            # Remove existing domain/range statements.
            for obj in objs:
                graph.remove((prop, pred, obj))
                if isinstance(obj, BNode):
                    _remove_union_bnode(obj)

            # Add single domain/range statement.
            if len(members) == 1:
                graph.add((prop, pred, next(iter(members))))
            else:
                class_expr = BNode()
                list_node = BNode()
                graph.add((class_expr, RDF.type, OWL.Class))
                graph.add((class_expr, OWL.unionOf, list_node))
                Collection(graph, list_node, sorted(members, key=str))
                graph.add((prop, pred, class_expr))


def load_with_prefixes(path: Path) -> Graph:
    """Load a TTL file and inject prefixes if they are missing."""
    g = Graph()
    ttl_text = path.read_text(encoding="utf-8")

    # Inject default prefixes when the file has none.
    if "@prefix" not in ttl_text:
        ttl_text = TURTLE_PREFIXES  + "\n" + ttl_text

    g.parse(data=ttl_text, format="turtle")
    return g


def extract_prefix_block(ttl_path: Path) -> str:
    """
    Extract @prefix and @base declarations from a Turtle file.
    Assumes they appear at the top of the file.
    """
    lines = ttl_path.read_text(encoding="utf-8").splitlines()
    prefix_lines = []

    for line in lines:
        if line.startswith("@prefix") or line.startswith("@base"):
            prefix_lines.append(line)
        elif prefix_lines:
            break

    return "\n".join(prefix_lines)


def apply_prefix_block(ttl_path: Path, prefix_block: str):
    """
    Replace existing prefix/base declarations in a TTL file with the given block.
    """
    lines = ttl_path.read_text(encoding="utf-8").splitlines()

    body = [
        line for line in lines
        if not line.startswith("@prefix") and not line.startswith("@base")
    ]

    ttl_path.write_text(
        prefix_block + "\n\n" + "\n".join(body),
        encoding="utf-8"
    )

def promote_flagged_modules(flagged_dir: Path, validated_dir: Path):
    """
    Promote manually corrected flagged modules to validated modules by renaming
    *_flagged.ttl -> *_validated.ttl and moving them.
    """

    if not flagged_dir.exists():
        return

    validated_dir.mkdir(parents=True, exist_ok=True)

    for flagged_file in flagged_dir.glob("*_flagged.ttl"):
        validated_name = flagged_file.name.replace("_flagged.ttl", "_validated.ttl")
        target_path = validated_dir / validated_name

        if target_path.exists():
            print(f"[SKIP] Validated module already exists: {validated_name}")
            continue

        print(f"[INFO] Promoting flagged module -> validated: {validated_name}")
        flagged_file.replace(target_path)


def update_ontology_metadata(graph: Graph) -> None:
    """
    Update ontology-level label and comment to reflect the merged core ontology.
    """
    # Find the ontology IRI (usually there is only one).
    ontology_iris = list(graph.subjects(RDF.type, OWL.Ontology))
    if not ontology_iris:
        print("[WARNING] No owl:Ontology declaration found. Skipping metadata update.")
        return

    ontology_iri = ontology_iris[0]

    # Replace any existing metadata.
    graph.remove((ontology_iri, RDFS.label, None))
    graph.remove((ontology_iri, RDFS.comment, None))

    # Add core ontology metadata.
    graph.add((ontology_iri, RDFS.label, Literal("Intralogistics Core Ontology", lang="en")))
    graph.add((
        ontology_iri,
        RDFS.comment,
        Literal(
            "Core ontology for describing intralogistics environments, created by extending a manually defined seed ontology with validated ontology modules generated from competency questions and curated through automated validation and manual correction.",
            lang="en",
        ),
    ))


def main():
    project_root = Path(__file__).resolve().parents[2]

    seed_path = project_root / "ontology" / "ilog_seed.ttl"
    validated_dir = project_root / "outputs" / "ontology_modules" / "validated_modules" / "ttl"
    flagged_dir = project_root/ "outputs"/ "ontology_modules" / "flagged_modules"/ "ttl"
    output_path = project_root / "ontology" / "ilog_core.ttl"

    if not seed_path.exists():
        print(f"[ERROR] Seed ontology not found at: {seed_path}")
        return
    
    promote_flagged_modules(flagged_dir, validated_dir)

    if not validated_dir.exists():
        print(f"[ERROR] No validated modules directory found: {validated_dir}")
        return

    print("[INFO] Loading seed ontology...")
    core_graph = load_with_prefixes(seed_path)
    print(f"[INFO] Seed ontology loaded with {len(core_graph)} triples.")

    validated_files = sorted(validated_dir.glob("*_validated.ttl"))

    if not validated_files:
        print("[WARNING] No validated modules to merge.")
        return

    print(f"[INFO] Found {len(validated_files)} validated modules.")

    # Merge all validated TTL modules
    for ttl_file in validated_files:
        print(f"[INFO] Merging module: {ttl_file.name}")
        module_graph = load_with_prefixes(ttl_file)
        before = len(core_graph)
        core_graph += module_graph
        after = len(core_graph)
        print(f"[INFO] Added {after - before} triples.")

    # Write final merged ontology
    print(f"[INFO] Writing merged ontology to {output_path}")
    deduplicate_comments(core_graph)
    normalize_domains_ranges_to_union(core_graph)
    update_ontology_metadata(core_graph)
    core_graph.serialize(destination=str(output_path), format="turtle")

    # Copy prefixes from seed ontology
    seed_prefix_block = extract_prefix_block(seed_path)
    apply_prefix_block(output_path, seed_prefix_block)

    print("[SUCCESS] Core ontology merge completed.")
    print(f"[SUCCESS] Total triples: {len(core_graph)}")


if __name__ == "__main__":
    main()
