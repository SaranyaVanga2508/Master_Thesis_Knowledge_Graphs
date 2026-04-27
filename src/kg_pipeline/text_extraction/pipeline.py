from pathlib import Path

from .extraction import run_extraction
from .definition import run_definition
from .canonicalization import run_canonicalization
from .fact_classification import run_fact_classification


def run_edc_pipeline(run_dir: Path) -> None:
    """
    Run the full EDC pipeline:
    Extraction -> Definition -> Canonicalization
    """
    print("Running EDC Phase 1: Extraction")
    run_extraction(run_dir)

    print("Running EDC Phase 2: Definition")
    run_definition(run_dir)

    print("Running EDC Phase 3: Canonicalization")
    run_canonicalization(run_dir)

    run_fact_classification(run_dir)

    print("EDC pipeline completed successfully")
