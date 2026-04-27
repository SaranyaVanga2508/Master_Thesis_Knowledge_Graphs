"""Pydantic models used by validation and extension stages."""
from __future__ import annotations
from typing import List, Optional
from pydantic import BaseModel, Field


class ClassDef(BaseModel):
    """Definition of an ontology class used in validation/extension."""

    iri_suffix: str = Field(
        ...,
        description="Local name of the class, e.g., Forklift, Pallet, AGV."
    )
    label: str = Field(
        ...,
        description="Human-readable rdfs:label for the class."
    )
    parent: str = Field(
        ...,
        description=(
            "Local name of the parent class. Must be one of: "
            "Entity, PhysicalObject, MobileObject, Location, Process, Actor "
            "or another class defined in the ontology."
        ),
    )
    comment: Optional[str] = Field(
        None,
        description="Optional rdfs:comment describing the class."
    )


class ObjectPropertyDef(BaseModel):
    """Definition of an ontology object property used in validation/extension."""

    iri_suffix: str = Field(
        ...,
        description="Local name of the property, e.g., transports, stores, locatedIn."
    )
    label: str = Field(
        ...,
        description="Human-readable rdfs:label for the property."
    )
    domain: str = Field(
        ...,
        description="Local name of the domain class."
    )
    range: str = Field(
        ...,
        description="Local name of the range class."
    )
    characteristics: List[str] = Field(
        default_factory=list,
        description="Optional OWL characteristics, e.g., ['Transitive', 'Symmetric']."
    )
    comment: Optional[str] = Field(
        None,
        description="Optional rdfs:comment describing the relation."
    )


class OntologyModule(BaseModel):
    """
    Structured representation of an ontology module.

    This model is used after generation, once TTL is parsed and validated.
    """

    cq_id: str = Field(
        ...,
        description="Identifier of the competency question, e.g., 'CQ1'."
    )
    cq_text: str = Field(
        ...,
        description="The text of the competency question."
    )
    classes: List[ClassDef] = Field(
        default_factory=list,
        description="Classes involved in this ontology module."
    )
    object_properties: List[ObjectPropertyDef] = Field(
        default_factory=list,
        description="Object properties involved in this ontology module."
    )
    axioms_turtle: str = Field(
        ...,
        description=(
            "Raw Turtle axioms representing this ontology module. "
            "Used as authoritative OWL serialization."
        ),
    )
