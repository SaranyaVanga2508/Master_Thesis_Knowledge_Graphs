from __future__ import annotations

import json
from typing import Literal, Dict, List

from .models import ClassificationOutput, BatchClassificationOutput
from .prompts import F3_CLASSIFY_PROMPT, F3_BATCH_CLASSIFY_PROMPT
from .json_utils import parse_llm_json

from shared.llm_client import call_llm


MissingElement = Literal["subject_class", "object_class", "predicate"]


def classify_concept_layer(
    *,
    concept_label: str,
    missing_element: MissingElement,
    subject: str,
    relation: str,
    object: str,
    llm_model: str | None = None,
) -> ClassificationOutput:
    """Classify a missing concept as DomainConcept or MiscConcept."""
    prompt = F3_CLASSIFY_PROMPT.format(
        concept_label=concept_label,
        missing_element=missing_element,
        subject=subject,
        relation=relation,
        object=object,
    )

    print(">> f3': Calling LLM for concept classification...")
    raw = call_llm(prompt, model_name=llm_model)
    print("OK f3': LLM response received")
    data = parse_llm_json(raw)
    return ClassificationOutput.model_validate(data)


def batch_classify_concepts(
    *,
    items: List[dict],
    llm_model: str | None = None,
) -> Dict[str, dict]:
    """
    Batched f3' classification.

    items: list of dicts with keys:
      - id, concept_label, missing_element, subject, relation, object

    Returns a dict keyed by id with classification details.
    """
    prompt = F3_BATCH_CLASSIFY_PROMPT.format(items_json=json.dumps(items, ensure_ascii=False, indent=2))

    print(">> f3' (batch): Calling LLM for concept classification...")
    raw = call_llm(prompt, model_name=llm_model)
    print("OK f3' (batch): LLM response received")

    data = parse_llm_json(raw)
    out = BatchClassificationOutput.model_validate(data)

    return {it.id: it.model_dump() for it in out.items}
