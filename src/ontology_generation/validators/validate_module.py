from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Dict, Any

from .ttl_extractor import TTLExtractor
from .term_typing import run_term_typing_validator
from .taxonomy_validation import run_taxonomy_validator
from .relation_validation import run_relation_validator
from .reasoner_check import run_reasoner_check
from .confidence import ScoreResult, aggregate_scores


CONFIDENCE_THRESHOLD = 0.90  # strict but realistic


def validate_single_module(
    project_root: Path,
    module_ttl_path: Path,
) -> Dict[str, Any]:
    """
    Validate one ontology module using:
      - Term Typing (LLM)
      - Taxonomy Validation (LLM)
      - Relation Validation (LLM)
      - Reasoner Check (symbolic)

    Input:
      - raw TTL ontology module

    Output:
      - validated or flagged TTL
      - JSON validation report
    """

    start_time = time.perf_counter()

    root = project_root
    raw_ttl = module_ttl_path
    module_id = module_ttl_path.stem.replace("_module", "")

    if not raw_ttl.exists():
        print(f"[WARN] Missing TTL for {module_id}, skipping.")
        return {
            "module_id": module_id,
            "runtime_seconds": None,
            "final_score": None,
            "reasoner_ok": False,
            "status": "missing_ttl",
        }

    # Parse TTL once.
    extractor = TTLExtractor(raw_ttl)

    # LLM-based validators.
    term_score: ScoreResult = run_term_typing_validator(extractor)
    tax_score: ScoreResult = run_taxonomy_validator(extractor)
    rel_score: ScoreResult = run_relation_validator(extractor)

    scores_map = {
        term_score.name: term_score,
        tax_score.name: tax_score,
        rel_score.name: rel_score,
    }

    final_score = aggregate_scores(scores_map)

    # Symbolic reasoner check.
    seed_onto = root / "ontology" / "ilog_seed.ttl"
    reasoner_res = run_reasoner_check(seed_onto, raw_ttl)
    reasoner_ok = reasoner_res.get("passed", False)

    # Output directories.
    validated_ttl_dir = root / "outputs" / "ontology_modules" / "validated_modules" / "ttl"
    validated_report_dir = root / "outputs" / "ontology_modules" / "validated_modules" / "report"
    flagged_ttl_dir = root / "outputs" / "ontology_modules" / "flagged_modules" / "ttl"
    flagged_report_dir = root / "outputs" / "ontology_modules" / "flagged_modules" / "report"

    validated_ttl_dir.mkdir(parents=True, exist_ok=True)
    validated_report_dir.mkdir(parents=True, exist_ok=True)
    flagged_ttl_dir.mkdir(parents=True, exist_ok=True)
    flagged_report_dir.mkdir(parents=True, exist_ok=True)

    # Validation report.
    report: Dict[str, Any] = {
        "module_id": module_id,
        "final_score": final_score,
        "threshold": CONFIDENCE_THRESHOLD,
        "scores": {
            s.name: {"score": s.score, "explanation": s.explanation}
            for s in scores_map.values()
        },
        "reasoner": reasoner_res,
    }

    accepted = final_score >= CONFIDENCE_THRESHOLD and reasoner_ok

    if accepted:
        shutil.copy2(raw_ttl, validated_ttl_dir / f"{module_id}_validated.ttl")
        with (validated_report_dir / f"{module_id}_report.json").open(
            "w", encoding="utf-8"
        ) as f:
            json.dump(report, f, indent=2, ensure_ascii=False)

        print(f"[OK] {module_id}: score={final_score:.2f}, reasoner={reasoner_ok}")
        status = "validated"
    else:
        shutil.copy2(raw_ttl, flagged_ttl_dir / f"{module_id}_flagged.ttl")
        with (flagged_report_dir / f"{module_id}_report.json").open(
            "w", encoding="utf-8"
        ) as f:
            json.dump(report, f, indent=2, ensure_ascii=False)

        print(f"[FLAGGED] {module_id}: score={final_score:.2f}, reasoner={reasoner_ok}")
        status = "flagged"

    runtime_sec = time.perf_counter() - start_time

    return {
        "module_id": module_id,
        "runtime_seconds": round(runtime_sec, 3),
        "final_score": round(final_score, 3),
        "reasoner_ok": reasoner_ok,
        "status": status,
    }
