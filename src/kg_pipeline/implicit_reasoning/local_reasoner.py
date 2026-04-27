from pathlib import Path
from rdflib import Graph
from owlrl import DeductiveClosure, OWLRL_Semantics


def run_implicit_reasoning_local(
    run_dir: Path,
    ontology_path: Path,
    kg1_file: str = "explicit_kg.ttl",
    output_file: str = "kg_enriched_local.ttl",
) -> None:
    """Run OWL RL reasoning locally without external services."""
    kg1_path = run_dir / kg1_file
    out_path = run_dir / output_file

    assert ontology_path.exists(), ontology_path
    assert kg1_path.exists(), kg1_path

    g = Graph()

    # Load TBox + ABox.
    g.parse(ontology_path, format="turtle")
    g.parse(kg1_path, format="turtle")

    # OWL RL materialization.
    DeductiveClosure(OWLRL_Semantics).expand(g)

    # Serialize enriched KG.
    g.serialize(destination=str(out_path), format="turtle")

    print(f"[IMPLICIT-LOCAL] Enriched KG written to {out_path.name}")
