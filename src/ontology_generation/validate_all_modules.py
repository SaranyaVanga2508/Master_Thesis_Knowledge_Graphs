from __future__ import annotations

import time
import csv
from pathlib import Path

from .validators.validate_module import validate_single_module


def main() -> None:
    project_root = Path(__file__).resolve().parents[2]

    # Input: raw TTL modules.
    raw_ttl_dir = project_root / "outputs" / "ontology_modules" / "raw_modules" / "ttl"

    if not raw_ttl_dir.exists():
        print(f"No raw TTL modules found at {raw_ttl_dir}")
        return

    ttl_files = sorted(raw_ttl_dir.glob("*_module.ttl"))
    print(f"Found {len(ttl_files)} raw TTL modules.")

    runtime_log = []
    total_start = time.perf_counter()

    for ttl_path in ttl_files:
        print(f"\n=== Validating module {ttl_path.name}")
        try:
            result = validate_single_module(project_root, ttl_path)
            runtime_log.append(result)
        except Exception as e:
            print(f"[ERROR] Failed to validate {ttl_path.name}: {e}")
            runtime_log.append({
                "module_id": ttl_path.stem,
                "runtime_seconds": None,
                "final_score": None,
                "reasoner_ok": False,
                "status": "error",
            })

    total_runtime = time.perf_counter() - total_start

    # Save runtime CSV.
    validation_dir = project_root / "outputs" / "ontology_modules" / "validated_modules"
    validation_dir.mkdir(parents=True, exist_ok=True)

    csv_path = validation_dir / "validation_runtime.csv"

    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "module_id",
                "runtime_seconds",
                "final_score",
                "reasoner_ok",
                "status",
            ],
        )
        writer.writeheader()
        writer.writerows(runtime_log)

    # Summary.
    validated = [r for r in runtime_log if r["status"] == "validated"]

    avg_runtime = (
        sum(r["runtime_seconds"] for r in validated if r["runtime_seconds"] is not None)
        / len(validated)
        if validated else 0.0
    )

    print("\n===== VALIDATION PHASE RUNTIME SUMMARY =====")
    print(f"Total validation runtime: {total_runtime:.2f} seconds")
    print(f"Average runtime per validated module: {avg_runtime:.2f} seconds")
    print(f"Runtime CSV saved to: {csv_path}")


if __name__ == "__main__":
    main()
