from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from shutil import copyfile
from typing import Optional, List, Dict, Any

from kg_pipeline.io.input_models import InputPackage
from kg_pipeline.io.input_acquisition import (
    create_from_text,
    create_from_image,
)
from kg_pipeline.image_description.prepare_input import ensure_text_representation
from kg_pipeline.text_extraction.pipeline import run_edc_pipeline
from kg_pipeline.alignment.run_alignment import run_alignment
from kg_pipeline.attribute_materialization.attr_materialization import (
    run_attribute_materialization,
)
from kg_pipeline.kg_construction.kg1_builder import build_kg1
from kg_pipeline.ontology_extension.runner import run_ontology_extension
from kg_pipeline.implicit_reasoning.local_reasoner import (
    run_implicit_reasoning_local,
)
from kg_pipeline.implicit_reasoning.postprocess import (
    filter_inferred_graph,
)
from shared.prefixes import TBOX_NS, ABOX_NS


# Global configuration.
RUNS_DIR = Path("outputs") / "kg_runs"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
CORE_ONTOLOGY_PATH = PROJECT_ROOT / "ontology" / "ilog_core.ttl"


def _write_status(
    run_id: str,
    stage: str,
    state: str,
    progress: Optional[int] = None,
    error: Optional[str] = None,
) -> None:
    """Write a status update for a run to status.json."""
    run_dir = RUNS_DIR / run_id
    out = run_dir / "status.json"
    payload = {
        "run_id": run_id,
        "stage": stage,
        "state": state,
        "progress": progress,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    if error:
        payload["error"] = error
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _timed(stage: str, timings: Dict[str, float], fn, *args, **kwargs):
    """Time a stage function and record the duration."""
    print(f"[{stage}] Starting")
    start = time.perf_counter()
    result = fn(*args, **kwargs)
    elapsed = time.perf_counter() - start
    timings[stage] = round(elapsed, 3)
    print(f"[{stage}] Completed in {timings[stage]} s")
    return result


def _save_timings(run_id: str, timings: Dict[str, float]) -> None:
    """Persist the stage timing breakdown to runtime.json."""
    run_dir = RUNS_DIR / run_id
    out = run_dir / "runtime.json"
    with out.open("w", encoding="utf-8") as f:
        json.dump(timings, f, indent=2)
    print(f"[RUNTIME] Timings written to {out.name}")


def _read_json(path: Path) -> Dict[str, Any]:
    """Read a JSON file and return the parsed object."""
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    """Write a JSON payload to disk."""
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _needs_extension(run_id: str) -> bool:
    """Return True if core alignment produced any needs_extension triples."""
    run_dir = RUNS_DIR / run_id
    needs_file = run_dir / "triples_needs_extension.json"
    if not needs_file.exists():
        raise FileNotFoundError("triples_needs_extension.json not found")

    data = _read_json(needs_file)
    counts = data.get("counts") or {}
    if "needs_extension" in counts:
        return counts["needs_extension"] > 0

    return bool(data.get("triples", []))


def _write_ontology_snapshot(run_id: str, ontology_path: Path) -> Path:
    """Copy the ontology into the run directory as ilog_extended.ttl."""
    run_dir = RUNS_DIR / run_id
    out_ont = run_dir / "ilog_extended.ttl"
    copyfile(ontology_path, out_ont)
    return out_ont


def _promote_core_alignment_to_extended(run_id: str) -> None:
    """
    Create extended alignment outputs by reusing core alignment results.
    This is used when no ontology extension is required.
    """
    run_dir = RUNS_DIR / run_id

    aligned_path = run_dir / "triples_aligned.json"
    valid_path = run_dir / "triples_valid.json"
    invalid_path = run_dir / "triples_invalid.json"

    if not valid_path.exists():
        raise FileNotFoundError("triples_valid.json not found")

    if aligned_path.exists():
        aligned = _read_json(aligned_path)
        aligned["phase"] = "ontology_alignment_and_validation_extended"
        _write_json(run_dir / "triples_aligned_extended.json", aligned)

    valid = _read_json(valid_path)
    valid["phase"] = "extended"
    _write_json(run_dir / "final_triples_valid_extended.json", valid)

    if invalid_path.exists():
        invalid = _read_json(invalid_path)
        invalid["phase"] = "extended"
        _write_json(run_dir / "triples_invalid_extended.json", invalid)


def load_input_package(run_id: str) -> InputPackage:
    """Load the input package for a run."""
    run_dir = RUNS_DIR / run_id
    input_json = run_dir / "input.json"

    if not input_json.exists():
        raise FileNotFoundError(f"input.json not found for run_id={run_id}")

    with input_json.open("r", encoding="utf-8") as f:
        data = json.load(f)

    return InputPackage(**data)


def save_input_package(pkg: InputPackage) -> None:
    """Save the input package back to input.json."""
    run_dir = RUNS_DIR / pkg.run_id
    input_json = run_dir / "input.json"

    with input_json.open("w", encoding="utf-8") as f:
        json.dump(pkg.__dict__, f, indent=2, ensure_ascii=False)


def ensure_input_txt(pkg: InputPackage) -> None:
    """Write input.txt if it does not exist for the run."""
    run_dir = RUNS_DIR / pkg.run_id
    input_txt = run_dir / "input.txt"

    if not input_txt.exists():
        input_txt.write_text(pkg.text, encoding="utf-8")


def prepare_input(pkg: InputPackage) -> InputPackage:
    """Ensure text exists, run domain checks, and persist input files."""
    print(f"[INPUT] Run ID   : {pkg.run_id}")
    print(f"[INPUT] Modality : {pkg.modality}")

    pkg = ensure_text_representation(pkg)
    ensure_input_txt(pkg)
    save_input_package(pkg)
    return pkg


def run_edc_stage(run_id: str) -> None:
    """Run the EDC text extraction pipeline."""
    run_edc_pipeline(RUNS_DIR / run_id)


def run_alignment_stage(run_id: str) -> None:
    """Run the core alignment stage against the core ontology."""
    assert CORE_ONTOLOGY_PATH.exists(), f"Ontology not found: {CORE_ONTOLOGY_PATH}"

    run_alignment(
        run_dir=RUNS_DIR / run_id,
        ontology_path=CORE_ONTOLOGY_PATH,
        tbox_ns=TBOX_NS,
        abox_ns=ABOX_NS,
        phase="core",
        class_aliases_path=None,
        prop_aliases_path=None,
    )


def run_extension_stage(run_id: str) -> Path:
    """
    Run ontology extension and return the extended ontology snapshot path.
    """
    run_dir = RUNS_DIR / run_id

    run_ontology_extension(
        run_dir=run_dir,
        ontology_path=CORE_ONTOLOGY_PATH,
        base_ns=TBOX_NS,
    )

    extended = run_dir / "ilog_extended.ttl"
    assert extended.exists(), "Extended ontology not produced"
    return extended


def run_final_alignment_stage(run_id: str, extended_ontology: Path) -> None:
    """Run alignment against the extended ontology."""
    run_dir = RUNS_DIR / run_id
    assert extended_ontology.exists(), "Extended ontology not found"

    run_alignment(
        run_dir=run_dir,
        ontology_path=extended_ontology,
        tbox_ns=TBOX_NS,
        abox_ns=ABOX_NS,
        phase="extended",
        class_aliases_path=None,
        prop_aliases_path=None,
    )


def run_attribute_materialization_stage(run_id: str) -> None:
    """Materialize attribute facts into ABox-ready assertions."""
    run_attribute_materialization(RUNS_DIR / run_id)


def run_kg1_stage(run_id: str) -> None:
    """Build KG1 from validated triples and materialized attributes."""
    build_kg1(
        run_dir=RUNS_DIR / run_id,
        output_file="explicit_kg.ttl",
    )


def run_implicit_reasoning_stage(
    run_id: str,
    ontology_path: Path,
) -> None:
    """Run local OWL RL reasoning."""
    run_dir = RUNS_DIR / run_id

    local_raw = run_dir / "kg_enriched_local.ttl"
    local_clean = run_dir / "kg_enriched_local_clean.ttl"

    run_implicit_reasoning_local(
        run_dir=run_dir,
        ontology_path=ontology_path,
        kg1_file="explicit_kg.ttl",
        output_file=local_raw.name,
    )

    filter_inferred_graph(local_raw, local_clean)


def run_pipeline_from_text(
    text: str,
    scenario: Optional[str] = None,
    tags: Optional[List[str]] = None,
) -> None:
    """Run the full pipeline from an inline text description."""
    pkg = create_from_text(
        text=text,
        scenario=scenario,
        tags=tags,
        runs_dir=RUNS_DIR,
    )
    _run_pipeline(pkg.run_id)


def run_pipeline_from_text_file(
    text_file: Path,
    scenario: Optional[str] = None,
    tags: Optional[List[str]] = None,
) -> None:
    """Run the full pipeline from a text file path."""
    if not text_file.exists():
        raise FileNotFoundError(text_file)

    text = text_file.read_text(encoding="utf-8")

    run_pipeline_from_text(
        text=text,
        scenario=scenario,
        tags=tags,
    )


def run_pipeline_from_image(
    image_path: Path,
    scenario: Optional[str] = None,
    tags: Optional[List[str]] = None,
) -> None:
    """Run the full pipeline from an image path."""
    pkg = create_from_image(
        image_path=image_path,
        scenario=scenario,
        tags=tags,
        runs_dir=RUNS_DIR,
    )
    _run_pipeline(pkg.run_id)


def run_pipeline_from_run_id(
    run_id: str,
) -> None:
    """Run the pipeline using an existing run directory."""
    _run_pipeline(run_id)


def _run_pipeline(
    run_id: str,
) -> None:
    """Internal orchestrator for the full KG pipeline."""
    timings: Dict[str, float] = {}
    t0 = time.perf_counter()

    current_stage: Optional[str] = None

    stage_progress = [
        ("input", 5),
        ("prepare_input", 10),
        ("edc", 25),
        ("alignment_core", 40),
        ("ontology_extension", 55),
        ("alignment_extended", 70),
        ("attribute_materialization", 80),
        ("kg1", 90),
        ("implicit_reasoning", 95),
        ("finalize", 100),
    ]

    stage_index = {name: pct for name, pct in stage_progress}

    try:
        # INPUT
        current_stage = "input"
        _write_status(run_id, "input", "running", stage_index["input"])
        pkg = _timed("input", timings, load_input_package, run_id)
        _write_status(run_id, "input", "completed", stage_index["input"])

        # PREPARE INPUT
        current_stage = "prepare_input"
        _write_status(run_id, "prepare_input", "running", stage_index["prepare_input"])
        _timed("prepare_input", timings, prepare_input, pkg)
        _write_status(run_id, "prepare_input", "completed", stage_index["prepare_input"])

        # EDC
        current_stage = "edc"
        _write_status(run_id, "edc", "running", stage_index["edc"])
        _timed("edc", timings, run_edc_stage, run_id)
        _write_status(run_id, "edc", "completed", stage_index["edc"])

        # ALIGNMENT (CORE)
        current_stage = "alignment_core"
        _write_status(run_id, "alignment_core", "running", stage_index["alignment_core"])
        _timed("alignment_core", timings, run_alignment_stage, run_id)
        _write_status(run_id, "alignment_core", "completed", stage_index["alignment_core"])

        if not _needs_extension(run_id):
            print("[PIPELINE] No extension needed; skipping ontology_extension and alignment_extended.")

            # ONTOLOGY EXTENSION (SKIPPED)
            current_stage = "ontology_extension"
            _write_status(run_id, "ontology_extension", "running", stage_index["ontology_extension"])
            extended_ontology: Path = _timed(
                "ontology_extension",
                timings,
                _write_ontology_snapshot,
                run_id,
                CORE_ONTOLOGY_PATH,
            )
            _write_status(run_id, "ontology_extension", "completed", stage_index["ontology_extension"])

            # ALIGNMENT (EXTENDED) (SKIPPED)
            current_stage = "alignment_extended"
            _write_status(run_id, "alignment_extended", "running", stage_index["alignment_extended"])
            _timed("alignment_extended", timings, _promote_core_alignment_to_extended, run_id)
            _write_status(run_id, "alignment_extended", "completed", stage_index["alignment_extended"])
        else:
            # ONTOLOGY EXTENSION
            current_stage = "ontology_extension"
            _write_status(run_id, "ontology_extension", "running", stage_index["ontology_extension"])
            extended_ontology = _timed("ontology_extension", timings, run_extension_stage, run_id)
            _write_status(run_id, "ontology_extension", "completed", stage_index["ontology_extension"])

            # ALIGNMENT (EXTENDED)
            current_stage = "alignment_extended"
            _write_status(run_id, "alignment_extended", "running", stage_index["alignment_extended"])
            _timed("alignment_extended", timings, run_final_alignment_stage, run_id, extended_ontology)
            _write_status(run_id, "alignment_extended", "completed", stage_index["alignment_extended"])

        # ATTRIBUTE MATERIALIZATION
        current_stage = "attribute_materialization"
        _write_status(run_id, "attribute_materialization", "running", stage_index["attribute_materialization"])
        _timed("attribute_materialization", timings, run_attribute_materialization_stage, run_id)
        _write_status(run_id, "attribute_materialization", "completed", stage_index["attribute_materialization"])

        # KG1 CONSTRUCTION
        current_stage = "kg1"
        _write_status(run_id, "kg1", "running", stage_index["kg1"])
        _timed("kg1", timings, run_kg1_stage, run_id)
        _write_status(run_id, "kg1", "completed", stage_index["kg1"])

        # IMPLICIT REASONING
        current_stage = "implicit_reasoning"
        _write_status(run_id, "implicit_reasoning", "running", stage_index["implicit_reasoning"])
        _timed(
            "implicit_reasoning",
            timings,
            run_implicit_reasoning_stage,
            run_id,
            extended_ontology,
        )
        _write_status(run_id, "implicit_reasoning", "completed", stage_index["implicit_reasoning"])

        timings["total"] = round(time.perf_counter() - t0, 3)
        _save_timings(run_id, timings)
        _write_status(run_id, "finalize", "completed", stage_index["finalize"])

        print("[PIPELINE] Pipeline completed")
    except Exception as exc:
        _write_status(
            run_id,
            stage=current_stage or "unknown",
            state="error",
            error=str(exc),
        )
        raise
