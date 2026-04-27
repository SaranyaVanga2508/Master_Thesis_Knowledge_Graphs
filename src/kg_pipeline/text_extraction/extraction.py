import json
from pathlib import Path
from typing import List

from shared.llm_client import call_llm
from .prompts import EDC_OIE_PROMPT


def extract_open_triples(text: str) -> List[List[str]]:
    """
    EDC Phase 1: Extract (Open Information Extraction)

    Input:
        - raw text description

    Output:
        - list of [subject, relation, object] triples
    """
    prompt = EDC_OIE_PROMPT.format(text=text)

    raw_output = call_llm(prompt).strip()

    # Remove markdown fences if the model adds them.
    if raw_output.startswith("```"):
        raw_output = raw_output.strip("`")
        raw_output = raw_output[
            raw_output.find("["): raw_output.rfind("]") + 1
        ]

    try:
        triples = json.loads(raw_output)
    except json.JSONDecodeError as e:
        raise ValueError(
            "EDC Extract phase failed to return valid JSON.\n"
            f"Raw output was:\n{raw_output}"
        ) from e

    # Minimal validation (EDC keeps this intentionally light).
    cleaned = []
    for t in triples:
        if (
            isinstance(t, list)
            and len(t) == 3
            and all(isinstance(x, str) for x in t)
        ):
            cleaned.append(t)

    return cleaned


def run_extraction(run_dir: Path) -> None:
    """
    Run EDC Phase 1 (Extraction) for a given KG run directory.

    Expects:
        - input.txt inside run_dir

    Produces:
        - triples_extracted.json inside run_dir
    """
    input_file = run_dir / "input.txt"
    if not input_file.exists():
        raise FileNotFoundError("input.txt not found in run directory")

    text = input_file.read_text(encoding="utf-8")

    triples = extract_open_triples(text)

    output = {
        "run_id": run_dir.name,
        "phase": "extraction",
        "method": "EDC-OIE",
        "triples": triples,
        "triples_count": len(triples),
    }

    out_file = run_dir / "triples_extracted.json"
    out_file.write_text(
        json.dumps(output, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print(f"STEP 2.1 complete -> {out_file}")
