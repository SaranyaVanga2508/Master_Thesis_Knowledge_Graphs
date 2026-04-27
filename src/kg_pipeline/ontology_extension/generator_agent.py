from __future__ import annotations

import json
from typing import List

from .models import (
    GenerationOutput,
    BatchProposalOutput,
    Proposal,
    ClassProposal,
    ObjectPropertyProposal,
)
from .prompts import F5_GENERATE_PROMPT, F5_BATCH_PROPOSE_PROMPT
from .json_utils import parse_llm_json

from shared.llm_client import call_llm


def _strip_ttl_headers(ttl: str) -> str:
    """
    Remove serialization-level statements from a TTL fragment.
    This keeps the fragment safe to append to an existing ontology.
    """
    cleaned_lines = []
    for line in ttl.splitlines():
        stripped = line.strip()
        if stripped.startswith("@prefix"):
            continue
        if stripped.startswith("@base"):
            continue
        if "owl:Ontology" in stripped:
            continue
        cleaned_lines.append(line)
    return "\n".join(cleaned_lines).strip()


def _ensure_entity_header_comments(ttl: str, base_ns: str) -> str:
    """
    Ensure each owl:Class or owl:ObjectProperty has a header comment
    with the full IRI directly above its declaration.
    """
    lines = ttl.splitlines()
    out: list[str] = []

    i = 0
    while i < len(lines):
        line = lines[i].rstrip()

        if " a owl:Class" in line:
            local_name = line.split(":")[1].split()[0]
            iri = f"{base_ns}{local_name}"
            if not (out and out[-1].startswith("### ")):
                out.append(f"### {iri}")
            out.append(line)
            i += 1
            continue

        if " a owl:ObjectProperty" in line:
            local_name = line.split(":")[1].split()[0]
            iri = f"{base_ns}{local_name}"
            if not (out and out[-1].startswith("### ")):
                out.append(f"### {iri}")
            out.append(line)
            i += 1
            continue

        out.append(line)
        i += 1

    return "\n".join(out).strip()


def generate_extension_ttl(
    *,
    base_ns: str,
    missing_list: List[str],
    layer: str,
    subject: str,
    relation: str,
    object: str,
    suggested_superclasses: List[str],
    known_properties: List[str],
    llm_model: str | None = None,
) -> GenerationOutput:
    """
    Generate a minimal TTL fragment for missing schema elements.
    This stays focused on proposing new classes/properties only.
    """
    prompt = F5_GENERATE_PROMPT.format(
        base_ns=base_ns,
        missing_list=missing_list,
        layer_for_new_classes=layer,
        subject=subject,
        relation=relation,
        object=object,
        suggested_superclasses=suggested_superclasses,
        known_properties=known_properties,
    )

    print(">> f5': Calling LLM for ontology generation...")
    raw = call_llm(prompt, model_name=llm_model)
    print("OK f5': LLM response received")

    data = parse_llm_json(raw)
    out = GenerationOutput.model_validate(data)

    ttl = out.ttl_fragment

    # Safety checks aligned with the current extension rules.
    if "owl:Class" in ttl:
        if layer == "MiscConcept":
            if "rdfs:subClassOf ilog:MiscConcept" not in ttl:
                raise ValueError(
                    "Ontology extension missing required superclass for MiscConcept class."
                )
        else:
            forbidden = [
                "rdfs:subClassOf ilog:DomainConcept",
                "rdfs:subClassOf ilog:MiscConcept",
            ]
            for pat in forbidden:
                if pat in ttl:
                    raise ValueError(
                        "Ontology extension uses forbidden superclass for DomainConcept class."
                    )

    # Prevent overly generic weakening (Entity is not allowed).
    forbidden_patterns = [
        "rdfs:domain ilog:Entity",
        "rdfs:range ilog:Entity",
    ]
    for pat in forbidden_patterns:
        if pat in ttl:
            raise ValueError(
                f"Ontology extension weakens schema using Entity.\n\nTTL:\n{ttl}"
            )

    # TTL must end cleanly.
    if not ttl.strip().endswith("."):
        raise ValueError(
            f"TTL fragment does not end with '.'\n\nTTL:\n{ttl}"
        )

    # Normalize fragment.
    ttl = _strip_ttl_headers(ttl)
    ttl = _ensure_entity_header_comments(ttl, base_ns)
    out.ttl_fragment = ttl

    return out


def batch_propose_extensions(
    *,
    base_ns: str,
    triples_payload: list[dict],
    suggested_superclasses: list[str],
    known_properties: list[str],
    llm_model: str | None = None,
) -> BatchProposalOutput:
    """
    Batched proposal step (no TTL output).
    Returns structured proposals only.
    """
    prompt = F5_BATCH_PROPOSE_PROMPT.format(
        base_ns=base_ns,
        suggested_superclasses=suggested_superclasses,
        known_properties=known_properties,
        triples_json=json.dumps(triples_payload, ensure_ascii=False, indent=2),
    )

    print(">> f5' (batch): Calling LLM for extension proposals...")
    raw = call_llm(prompt, model_name=llm_model)
    print("OK f5' (batch): LLM response received")

    data = parse_llm_json(raw)
    return BatchProposalOutput.model_validate(data)


def as_iri(name: str) -> str:
    """Convert a class/property name into an ilog-prefixed IRI."""
    if ":" in name:
        return name
    return f"ilog:{name}"


def proposal_to_ttl(proposal: Proposal, base_ns: str) -> str:
    """
    Deterministic conversion from proposal to Turtle axioms.

    Note: domain/range here are initial guesses and may be adjusted later.
    """
    if proposal.type == "Class":
        p: ClassProposal = proposal  # type: ignore[assignment]
        iri = f"{base_ns}{p.name}"

        return (
            f"### {iri}\n"
            f"ilog:{p.name} a owl:Class ;\n"
            f"    rdfs:label \"{p.label}\"@en ;\n"
            f"    rdfs:subClassOf {as_iri(p.superclass)} ;\n"
            f"    rdfs:comment \"{p.comment}\" ."
        )

    if proposal.type == "ObjectProperty":
        p: ObjectPropertyProposal = proposal  # type: ignore[assignment]
        iri = f"{base_ns}{p.name}"

        return (
            f"### {iri}\n"
            f"ilog:{p.name} a owl:ObjectProperty ;\n"
            f"    rdfs:label \"{p.label}\"@en ;\n"
            f"    rdfs:domain {as_iri(p.domain)} ;\n"
            f"    rdfs:range {as_iri(p.range)} ;\n"
            f"    rdfs:comment \"{p.comment}\" ."
        )

    raise ValueError(f"Unsupported proposal type: {proposal}")


def build_ttl_fragment_for_triple(
    *,
    triple_id: str,
    proposals: list[Proposal],
    base_ns: str,
) -> str:
    """Build a TTL fragment for one triple from its proposals."""
    parts: list[str] = []
    for p in proposals:
        if getattr(p, "triple_id", None) == triple_id:
            parts.append(proposal_to_ttl(p, base_ns))

    ttl = "\n\n".join(parts).strip()
    ttl = _strip_ttl_headers(ttl)
    ttl = _ensure_entity_header_comments(ttl, base_ns)
    return ttl
