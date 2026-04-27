from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Tuple, Union


def _read_json(path: Path) -> Dict:
    """Read a JSON file and return the parsed object."""
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Dict) -> None:
    """Write a JSON payload to disk."""
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )


def extract_numeric(value: str) -> str | None:
    """Extract the first numeric value found in a string."""
    m = re.search(r"(\d+(\.\d+)?)", value)
    return m.group(1) if m else None


def extract_range(value: str) -> Tuple[str, str] | None:
    """Extract a numeric range expressed as 'a,b' or 'a-b'."""
    m = re.search(r"(\d+(\.\d+)?)\s*[,\-]\s*(\d+(\.\d+)?)", value)
    if m:
        return m.group(1), m.group(3)
    return None


def extract_point(value: str) -> Tuple[str, str] | None:
    """Extract a 2D point expressed as '(x, y)'."""
    m = re.search(
        r"\(?\s*(\d+(\.\d+)?)\s*,\s*(\d+(\.\d+)?)\s*\)?",
        value
    )
    if m:
        return m.group(1), m.group(3)
    return None


def extract_number_and_unit(value: str) -> Tuple[str, str] | None:
    """
    Extract number + unit from strings like:
      - 850kg
      - 850 kg
      - 0.85 ton
    """
    m = re.match(r"\s*(\d+(\.\d+)?)\s*([a-zA-Z]+)\s*$", value)
    if m:
        return m.group(1), m.group(3).lower()
    return None


def infer_and_normalize(value: str) -> Union[Tuple[str, str], Dict]:
    """
    Normalize value and infer datatype.

    Returns:
      - ("value", "datatype") for scalar attributes
      - {"type": "range", "min": x, "max": y}
      - {"type": "point", "x": x, "y": y}
      - {"type": "number_with_unit", "value": x, "unit": u}
    """
    if value is None:
        return value, "unknown"

    v = str(value).strip()

    # Step 1: coordinate (x, y).
    pt = extract_point(v)
    if pt:
        return {"type": "point", "x": pt[0], "y": pt[1]}

    # Step 2: numeric range (a, b).
    r = extract_range(v)
    if r:
        return {"type": "range", "min": r[0], "max": r[1]}

    # Step 3: number with unit (850kg).
    nu = extract_number_and_unit(v)
    if nu:
        return {
            "type": "number_with_unit",
            "value": nu[0],
            "unit": nu[1],
        }

    # Step 4: boolean.
    if v.lower() in {"true", "false"}:
        return v.lower(), "boolean"

    # Step 5: single numeric.
    num = extract_numeric(v)
    if num:
        return num, "number"

    # Step 6: fallback.
    return v, "string"


def run_attribute_materialization(run_dir: Path) -> None:
    """Materialize attribute facts into ABox-ready structures."""
    classified_file = run_dir / "classified_triples.json"
    valid_file = run_dir / "final_triples_valid_extended.json"

    if not classified_file.exists():
        raise FileNotFoundError("classified_triples.json not found")
    if not valid_file.exists():
        raise FileNotFoundError("final_triples_valid_extended.json not found")

    classified = _read_json(classified_file)
    valid = _read_json(valid_file)

    attribute_facts: List[List[str]] = classified.get("attribute_facts", [])
    valid_triples: List[Dict] = valid.get("triples", [])

    # Subject -> individual IRI registry.
    subject_to_individual: Dict[str, str] = {}
    for t in valid_triples:
        s = t.get("subject")
        iri = t.get("subject_individual_iri")
        if s and iri:
            subject_to_individual[s] = iri

    materialized = []
    skipped = []

    # Materialization loop.
    for s, p, o in attribute_facts:
        if s not in subject_to_individual:
            skipped.append({
                "subject": s,
                "attribute": p,
                "value": o,
                "reason": "SUBJECT_NOT_IN_ABOX"
            })
            continue

        norm = infer_and_normalize(o)

        # Coordinate -> X / Y.
        if isinstance(norm, dict) and norm.get("type") == "point":
            materialized.extend([
                {
                    "subject": s,
                    "subject_individual_iri": subject_to_individual[s],
                    "attribute": f"{p}X",
                    "value": norm["x"],
                    "datatype": "number",
                    "source": "edc_attribute_fact",
                },
                {
                    "subject": s,
                    "subject_individual_iri": subject_to_individual[s],
                    "attribute": f"{p}Y",
                    "value": norm["y"],
                    "datatype": "number",
                    "source": "edc_attribute_fact",
                }
            ])
            continue

        # Range -> Min / Max.
        if isinstance(norm, dict) and norm.get("type") == "range":
            materialized.extend([
                {
                    "subject": s,
                    "subject_individual_iri": subject_to_individual[s],
                    "attribute": f"{p}Min",
                    "value": norm["min"],
                    "datatype": "number",
                    "source": "edc_attribute_fact",
                },
                {
                    "subject": s,
                    "subject_individual_iri": subject_to_individual[s],
                    "attribute": f"{p}Max",
                    "value": norm["max"],
                    "datatype": "number",
                    "source": "edc_attribute_fact",
                }
            ])
            continue

        # Number with unit -> Value + Unit.
        if isinstance(norm, dict) and norm.get("type") == "number_with_unit":
            materialized.extend([
                {
                    "subject": s,
                    "subject_individual_iri": subject_to_individual[s],
                    "attribute": f"{p}Value",
                    "value": norm["value"],
                    "datatype": "number",
                    "source": "edc_attribute_fact",
                },
                {
                    "subject": s,
                    "subject_individual_iri": subject_to_individual[s],
                    "attribute": f"{p}Unit",
                    "value": norm["unit"],
                    "datatype": "string",
                    "source": "edc_attribute_fact",
                }
            ])
            continue

        # Scalar attribute.
        value, datatype = norm
        materialized.append({
            "subject": s,
            "subject_individual_iri": subject_to_individual[s],
            "attribute": p,
            "value": value,
            "datatype": datatype,
            "source": "edc_attribute_fact",
        })

    # Write outputs.
    out_materialized = {
        "run_id": run_dir.name,
        "phase": "attribute_materialization",
        "method": "ABox-scoped attribute grounding (ontology-agnostic)",
        "counts": {
            "materialized": len(materialized),
            "skipped": len(skipped),
        },
        "attributes": materialized,
    }

    out_skipped = {
        "run_id": run_dir.name,
        "phase": "attribute_materialization",
        "skipped": skipped,
    }

    _write_json(run_dir / "attributes_materialized.json", out_materialized)
    _write_json(run_dir / "attributes_skipped.json", out_skipped)

    print("STEP 4 complete: attribute materialization")
    print(f"  - attributes_materialized.json ({len(materialized)})")
    print(f"  - attributes_skipped.json ({len(skipped)})")
