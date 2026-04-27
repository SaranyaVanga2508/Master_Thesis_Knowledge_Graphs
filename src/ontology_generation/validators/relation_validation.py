from __future__ import annotations

import json
import re
from typing import List

from pydantic import BaseModel, ValidationError

from ..config import get_llm
from .confidence import ScoreResult
from .ttl_extractor import TTLExtractor


class RelationLLMResult(BaseModel):
    score: float
    explanation: str


def extract_json(text: str) -> str:
    """Extract the first JSON object from an LLM response."""
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    return match.group(0) if match else ""


def _build_properties_summary(extractor: TTLExtractor) -> str:
    """Build a compact summary of object properties."""
    lines: List[str] = []
    for prop in extractor.get_object_properties():
        name = prop["name"]
        domain = prop["domain"]
        rng = prop["range"]
        comment = prop.get("comment", "")
        lines.append(f"- {name}({domain} -> {rng})  {comment}")
    return "\n".join(lines)


def run_relation_validator(extractor: TTLExtractor) -> ScoreResult:
    """
    LLM-based relation validation using TTL-derived structure.
    Checks semantic correctness of domain/range assignments.
    """
    llm = get_llm()
    props_summary = _build_properties_summary(extractor)

    if not props_summary:
        return ScoreResult(
            name="relations",
            score=0.6,
            explanation="No object properties defined; neutral relation score.",
        )

    system_prompt = (
        "You are validating object properties in an intralogistics ontology module.\n\n"
        "IMPORTANT FORMAT RULES:\n"
        "- NEVER output code fences.\n"
        "- NEVER return markdown.\n"
        "- Respond ONLY with a pure JSON object.\n\n"
        "For each property you will see: name(domain -> range).\n"
        "Judge whether these relations are semantically correct for intralogistics.\n\n"
        "Return JSON with:\n"
        "  - \"score\": number between 0 and 1\n"
        "  - \"explanation\": short summary\n\n"
        "RELATION VALIDATION RULES:\n"
        "- Property names MUST follow lowerCamelCase.\n"
        "- Penalize duplicate property names.\n"
        "- Evaluate whether domain and range respect intralogistics semantics.\n"
        "- Penalize impossible actions (e.g., Shelf moves Pallet).\n"
        "- Penalize inverted semantics.\n"
        "- Penalize external or irrelevant concepts.\n"
        "- Score higher if all relations are semantically correct.\n"
        "- Do NOT penalize modules for having few object properties if they are correct.\n"
    )

    user_prompt = (
        "Here are the object properties in this ontology module:\n\n"
        f"{props_summary}\n\n"
        "Evaluate how semantically correct these are for an intralogistics warehouse ontology.\n"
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
            name="relations",
            score=0.3,
            explanation="Relation validator did not return valid JSON.",
        )

    try:
        data = json.loads(json_str)
        parsed = RelationLLMResult.model_validate(data)
        return ScoreResult(
            name="relations",
            score=max(0.0, min(1.0, parsed.score)),
            explanation=parsed.explanation,
        )
    except (json.JSONDecodeError, ValidationError) as e:
        return ScoreResult(
            name="relations",
            score=0.3,
            explanation=f"Failed to parse relation validation result: {e}",
        )
