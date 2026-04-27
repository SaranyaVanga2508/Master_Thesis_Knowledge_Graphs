import json
import logging
from pathlib import Path
from typing import Dict, List

from shared.llm_client import call_llm
from .prompts import EDC_DEFINITION_PROMPT


def run_definition(run_dir: Path) -> None:
    """
    EDC Phase 2: Definition

    Reads:
        - input.txt
        - triples_extracted.json

    Produces:
        - predicate_definitions.json
        - triples_defined.json
    """
    input_file = run_dir / "input.txt"
    if not input_file.exists():
        raise FileNotFoundError("input.txt not found in run directory")

    text = input_file.read_text(encoding="utf-8")

    extracted_file = run_dir / "triples_extracted.json"
    if not extracted_file.exists():
        raise FileNotFoundError("triples_extracted.json not found")

    data = json.loads(extracted_file.read_text(encoding="utf-8"))
    triples: List[List[str]] = data.get("triples", [])

    if not triples:
        raise ValueError("No triples found in triples_extracted.json")

    # Build prompt (EDC style: one call).
    prompt = EDC_DEFINITION_PROMPT.format(
        text=text,
        triplets=json.dumps(triples, indent=2, ensure_ascii=False),
    )

    raw_output = call_llm(prompt).strip()

    # Remove markdown fences if the model adds them.
    if raw_output.startswith("```"):
        raw_output = raw_output.strip("`")
        raw_output = raw_output[
            raw_output.find("{"): raw_output.rfind("}") + 1
        ]

    try:
        definitions: Dict[str, str] = json.loads(raw_output)
    except json.JSONDecodeError as e:
        raise ValueError(
            "EDC Definition phase failed to return valid JSON.\n"
            f"Raw output was:\n{raw_output}"
        ) from e

    defs_file = run_dir / "predicate_definitions.json"
    defs_file.write_text(
        json.dumps(definitions, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    # Enrich triples into triples_defined.json.
    enriched_triples = []
    missing_definitions = []

    for s, r, o in triples:
        if r not in definitions:
            logging.warning(
                f"[DEFINITION] No definition found for relation '{r}'. "
                "Using fallback surface-based definition."
            )
            definition = (
                "No definition generated; meaning inferred directly "
                "from the relation phrase as used in the text."
            )
            missing_definitions.append(r)
        else:
            definition = definitions[r]

        enriched_triples.append(
            {
                "subject": s,
                "relation": r,
                "object": o,
                "relation_definition": definition,
            }
        )

    out = {
        "run_id": run_dir.name,
        "phase": "definition",
        "method": "EDC-Definition",
        "triples": enriched_triples,
        "triples_count": len(enriched_triples),
    }

    # Optional: report missing definitions for debugging.
    if missing_definitions:
        out["missing_definitions"] = sorted(set(missing_definitions))

    out_file = run_dir / "triples_defined.json"
    out_file.write_text(
        json.dumps(out, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print("STEP 2.2 complete")
    print(f"  - {defs_file}")
    print(f"  - {out_file}")

    if missing_definitions:
        print(
            f"  Warning: missing definitions for {len(set(missing_definitions))} relation(s): "
            f"{sorted(set(missing_definitions))}"
        )
