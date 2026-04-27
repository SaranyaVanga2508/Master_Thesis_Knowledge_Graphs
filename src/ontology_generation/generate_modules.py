from __future__ import annotations

from pathlib import Path
from typing import Dict
import yaml
import time
import csv
import random

from .generation_chain import (
    generate_module_for_cq,
    build_ontology_generation_chain,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
OUTPUT_DIR = PROJECT_ROOT / "outputs" / "ontology_modules" / "raw_modules"


def load_cqs() -> Dict[str, str]:
    """Load competency questions from data/cqs.yaml."""
    cqs_file = DATA_DIR / "cqs.yaml"
    with cqs_file.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    return {
        entry["id"]: entry["text"]
        for entry in data.get("cqs", [])
    }


def looks_like_ttl_module(text: str) -> bool:
    """Basic sanity check for empty output and forbidden tokens."""
    if not text or not text.strip():
        return False

    banned_tokens = ["```", "@prefix", "PREFIX", "owl:Ontology"]
    if any(tok in text for tok in banned_tokens):
        return False

    required_signals = [
        "rdf:type owl:Class",
        "rdf:type owl:ObjectProperty",
        "a owl:Class",
        "a owl:ObjectProperty",
    ]

    return any(sig in text for sig in required_signals)


def run_with_retries(fn, max_attempts: int = 3, base_sleep: float = 2.0):
    """Retry a callable with exponential backoff."""
    last_exc = None

    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except Exception as e:
            last_exc = e
            sleep_s = base_sleep * (2 ** (attempt - 1)) + random.uniform(0, 0.5)
            print(
                f"Attempt {attempt}/{max_attempts} failed: {e}. "
                f"Retrying in {sleep_s:.1f}s..."
            )
            time.sleep(sleep_s)

    raise last_exc


def save_ttl_module(cq_id: str, cq_text: str, axioms_turtle: str) -> None:
    """Write the raw ontology module to a TTL file."""
    raw_dir_ttl = OUTPUT_DIR / "ttl"
    raw_dir_ttl.mkdir(parents=True, exist_ok=True)

    ttl_path = raw_dir_ttl / f"{cq_id}_module.ttl"

    with ttl_path.open("w", encoding="utf-8") as f:
        f.write(f"# Raw ontology module generated for {cq_id}\n")
        f.write(f"# CQ: {cq_text}\n\n")
        f.write(axioms_turtle.strip())
        f.write("\n")

    print(f"Saved TTL: {ttl_path}")


def main() -> None:
    cqs = load_cqs()
    print(f"Loaded {len(cqs)} competency questions.")

    runtime_log = []
    total_start_time = time.perf_counter()

    # Build the generator once and reuse it for all CQs.
    generator = build_ontology_generation_chain()

    for cq_id, cq_text in cqs.items():
        print(f"\n=== Generating module for {cq_id}: {cq_text}")
        cq_start_time = time.perf_counter()

        try:
            axioms_turtle = run_with_retries(
                lambda: generate_module_for_cq(generator, cq_id, cq_text)
            )

            if not looks_like_ttl_module(axioms_turtle):
                raise ValueError(
                    "LLM output failed TTL sanity check "
                    "(empty / malformed / forbidden tokens)."
                )

            save_ttl_module(cq_id, cq_text, axioms_turtle)
            status = "success"

        except Exception as e:
            print(f"Error generating module for {cq_id}: {e}")
            status = "failed"

        cq_runtime = time.perf_counter() - cq_start_time
        runtime_log.append(
            {
                "cq_id": cq_id,
                "runtime_seconds": round(cq_runtime, 3),
                "status": status,
            }
        )

        print(f"Runtime for {cq_id}: {cq_runtime:.2f} seconds")

    total_runtime = time.perf_counter() - total_start_time

    # Write the runtime summary to CSV.
    runtime_csv_path = OUTPUT_DIR / "generation_runtime.csv"
    runtime_csv_path.parent.mkdir(parents=True, exist_ok=True)

    with runtime_csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["cq_id", "runtime_seconds", "status"],
        )
        writer.writeheader()
        writer.writerows(runtime_log)

    successful = [r["runtime_seconds"] for r in runtime_log if r["status"] == "success"]
    avg_runtime = sum(successful) / len(successful) if successful else 0.0

    print("\n===== ONTOLOGY GENERATION RUNTIME SUMMARY =====")
    print(f"Total runtime: {total_runtime:.2f} seconds")
    print(f"Average runtime per CQ: {avg_runtime:.2f} seconds")
    print(f"Runtime log saved to: {runtime_csv_path}")


if __name__ == "__main__":
    main()
