from __future__ import annotations

from typing import List, Literal, Optional, Union
from pydantic import BaseModel, Field, field_validator


Layer = Literal["DomainConcept", "MiscConcept"]


class ExtensionCandidate(BaseModel):
    subject: str
    relation: str
    object: str
    original_relation: Optional[str] = None

    # Alignment output.
    status: str

    reason: List[str] = Field(
        default_factory=list,
        description="Reasons why the triple requires ontology extension"
    )

    confidence: float

    subject_class_iri: Optional[str] = None
    predicate_iri: Optional[str] = None
    object_class_iri: Optional[str] = None

    method: Optional[dict] = None

    # Normalize reason to a list for consistent downstream handling.
    @field_validator("reason", mode="before")
    @classmethod
    def normalize_reason(cls, v):
        """Normalize reason to a list if a single string is provided."""
        if isinstance(v, str):
            return [v]
        return v


class ClassificationOutput(BaseModel):
    concept_label: str
    classification: Layer
    confidence: float = Field(ge=0.0, le=1.0)
    justification: str


class GenerationOutput(BaseModel):
    """
    TTL fragment to be appended to the ontology.
    Must contain only additions.
    """
    ttl_fragment: str
    created_iris: List[str]
    notes: Optional[str] = None


class VerificationReport(BaseModel):
    status: Literal["approved", "rejected"]
    reason: Optional[str] = None
    checks: dict


class ClassProposal(BaseModel):
    type: Literal["Class"]
    triple_id: str
    name: str  # CamelCase
    label: str
    superclass: str  # local name, e.g. "PhysicalObject"
    layer: Optional[Layer] = None
    comment: str


class ObjectPropertyProposal(BaseModel):
    type: Literal["ObjectProperty"]
    triple_id: str
    name: str  # lowerCamelCase
    label: str
    domain: str  # local name, e.g. "Forklift" or "MobileObject"
    range: str  # local name, e.g. "Worker" or "Actor"
    comment: str


Proposal = Union[ClassProposal, ObjectPropertyProposal]


class BatchClassificationItem(BaseModel):
    id: str
    concept_label: str
    classification: Layer
    confidence: float = Field(ge=0.0, le=1.0)
    justification: str


class BatchClassificationOutput(BaseModel):
    items: List[BatchClassificationItem]


class BatchProposalOutput(BaseModel):
    proposals: List[Proposal]


class BatchPredicateReuseItem(BaseModel):
    id: str
    action: Literal["reuse", "extend", "ignore"]

    # Present if action == "reuse".
    reuse_predicate: Optional[str] = None
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    justification: Optional[str] = None

    # Present if action == "ignore".
    reason: Optional[str] = None


class BatchPredicateReuseOutput(BaseModel):
    items: List[BatchPredicateReuseItem]
