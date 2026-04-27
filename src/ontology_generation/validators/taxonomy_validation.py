from __future__ import annotations

import json
import re
from typing import List

from pydantic import BaseModel, ValidationError

from ..config import get_llm
from .confidence import ScoreResult
from .ttl_extractor import TTLExtractor


class TaxonomyLLMResult(BaseModel):
    score: float
    explanation: str


def extract_json(text: str) -> str:
    """Extract the first JSON object from an LLM response."""
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    return match.group(0) if match else ""


def _build_relations_summary(extractor: TTLExtractor) -> str:
    """
    Build a readable summary of subclass relations.
    Groups multiple parents per class to represent multiple inheritance.
    """
    parents_map = {}

    for child, parent in extractor.get_subclass_pairs():
        parents_map.setdefault(child, []).append(parent)

    lines: List[str] = []
    for child, parents in parents_map.items():
        unique_parents = sorted(set(parents))
        parents_str = ", ".join(unique_parents)
        lines.append(f"- {child} subClassOf {{{parents_str}}}")

    return "\n".join(lines)


def run_taxonomy_validator(extractor: TTLExtractor) -> ScoreResult:
    """
    LLM-based taxonomy validation using TTL-derived structure.
    Checks whether subclass relations are semantically plausible.
    """
    llm = get_llm()
    relations_text = _build_relations_summary(extractor)

    if not relations_text:
        return ScoreResult(
            name="taxonomy",
            score=0.8,
            explanation="No subclass relations found; neutral taxonomy score.",
        )

    system_prompt = (
        "You are validating subclass (taxonomy) relations in an intralogistics ontology module.\n\n"
        "IMPORTANT FORMAT RULES:\n"
        "- NEVER output code fences.\n"
        "- NEVER use markdown.\n"
        "- Return ONLY a raw JSON object.\n\n"
        "You will see Child subClassOf Parent pairs. Judge how semantically plausible they are.\n\n"
        "Return a JSON object with:\n"
        "  - \"score\": a number between 0 and 1\n"
        "  - \"explanation\": short justification\n\n"
        "TAXONOMY VALIDATION RULES:\n"
        "- A subclass must be a more specific type of its parent.\n"
        "- Parents must follow the seed ontology structure:\n"
        "    PhysicalObject -> tangible warehouse objects.\n"
        "    MobileObject -> movable equipment.\n"
        "    Actor -> human workers or autonomous robots.\n"
        "    Process -> tasks or operations.\n"
        "    Location -> spatial areas.\n"
        "- Flag incorrect subclassing (e.g., Worker subClassOf PhysicalObject).\n"
        "- Flag circular or redundant subclass relations.\n"
        "- Flag external or irrelevant concepts.\n"
        "- All class names MUST follow UpperCamelCase.\n"
        "- Do NOT penalize modules for having few subclass relations if they are correct.\n"
    )

    user_prompt = (
        "Here are the subclass relations (Child subClassOf Parent) in this ontology module:\n\n"
        f"{relations_text}\n\n"
        "Evaluate their semantic correctness in an intralogistics warehouse context.\n"
        "Respond ONLY with the JSON object described above."
    )

    combined_prompt = system_prompt + "\n" + user_prompt

    response = llm.generate_content(
        [
            {
                "role": "user",
                "parts": [combined_prompt],
            }
        ]
    )

    raw_output = response.text.strip()
    json_str = extract_json(raw_output)

    if not json_str:
        return ScoreResult(
            name="taxonomy",
            score=0.3,
            explanation="Taxonomy validator did not return valid JSON.",
        )

    try:
        data = json.loads(json_str)
        parsed = TaxonomyLLMResult.model_validate(data)
        return ScoreResult(
            name="taxonomy",
            score=max(0.0, min(1.0, parsed.score)),
            explanation=parsed.explanation,
        )
    except (json.JSONDecodeError, ValidationError) as e:
        return ScoreResult(
            name="taxonomy",
            score=0.3,
            explanation=f"Failed to parse taxonomy validation result: {e}",
        )
