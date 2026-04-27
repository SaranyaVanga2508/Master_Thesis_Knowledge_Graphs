from __future__ import annotations

import json
import re
from typing import List

from pydantic import BaseModel, ValidationError

from ..config import get_llm
from .confidence import ScoreResult
from .ttl_extractor import TTLExtractor


class TermTypingLLMResult(BaseModel):
    score: float
    explanation: str


def extract_json(text: str) -> str:
    """Extract the first JSON object from an LLM response."""
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    return match.group(0) if match else ""


def _build_classes_summary(extractor: TTLExtractor) -> str:
    """
    Build a readable summary of classes and their parents.
    Groups multiple parents per class to represent multiple inheritance.
    """
    parents_map = {}

    for child, parent in extractor.get_subclass_pairs():
        parents_map.setdefault(child, []).append(parent)

    lines: List[str] = []
    for cls, parents in parents_map.items():
        unique_parents = sorted(set(parents))
        parents_str = ", ".join(unique_parents)
        lines.append(f"- {cls} (parents: {parents_str})")

    return "\n".join(lines)


def run_term_typing_validator(extractor: TTLExtractor) -> ScoreResult:
    """LLM-based term typing validation using TTL-derived structure."""
    llm = get_llm()
    classes_summary = _build_classes_summary(extractor)

    if not classes_summary:
        return ScoreResult(
            name="term_typing",
            score=0.8,
            explanation="No classes defined in module; neutral term typing score.",
        )

    system_prompt = (
        "You are validating an intralogistics ontology module (term typing step).\n\n"
        "IMPORTANT FORMAT RULES:\n"
        "- NEVER output code fences.\n"
        "- NEVER wrap your response in markdown.\n"
        "- Return ONLY pure JSON.\n\n"
        "You will see a list of ontology classes with their parent class.\n"
        "Judge how semantically plausible and intralogistics-relevant they are.\n\n"
        "Return a single JSON object with:\n"
        "  - \"score\": a number between 0 and 1\n"
        "  - \"explanation\": short explanation of issues or strengths.\n\n"
        "ADDITIONAL VALIDATION RULES:\n"
        "- PhysicalObject -> tangible items (e.g., Pallet, Box, Shelf).\n"
        "- MobileObject -> movable machinery (e.g., Forklift, AGV).\n"
        "- Location -> spatial areas (e.g., Zone, Rack).\n"
        "- Actor -> human workers or autonomous robots.\n"
        "- Process -> tasks or operations.\n"
        "- Class names MUST follow UpperCamelCase.\n"
        "- Flag incorrect or inconsistent parents.\n"
        "- Flag external or irrelevant concepts.\n"
        "- Flag duplicate class names.\n"
        "- Do NOT penalize modules for being small or minimal if they are correct.\n\n"
    )

    user_prompt = (
        "Here are the classes defined in this ontology module:\n\n"
        f"{classes_summary}\n\n"
        "Evaluate how appropriate they are for an intralogistics warehouse ontology.\n"
        "Respond ONLY with a JSON object as described earlier."
    )

    # Gemini does not support a system role.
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
            name="term_typing",
            score=0.3,
            explanation="Term typing validator did not return valid JSON.",
        )

    try:
        data = json.loads(json_str)
        parsed = TermTypingLLMResult.model_validate(data)
        return ScoreResult(
            name="term_typing",
            score=max(0.0, min(1.0, parsed.score)),
            explanation=parsed.explanation,
        )
    except (json.JSONDecodeError, ValidationError) as e:
        return ScoreResult(
            name="term_typing",
            score=0.3,
            explanation=f"Failed to parse term typing result: {e}",
        )
