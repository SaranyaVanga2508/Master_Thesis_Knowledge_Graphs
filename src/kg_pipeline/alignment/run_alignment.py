from __future__ import annotations

import json
import hashlib
from pathlib import Path
from typing import Dict, Any, Optional, Literal
from collections import Counter

from .ontology_index import build_ontology_index
from .aligner import align_triples, results_to_json


def _read_json(path: Path) -> Dict[str, Any]:
    """Read a JSON file and return the parsed object."""
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    """Write a JSON payload to disk."""
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def run_alignment(
    *,
    run_dir: Path,
    ontology_path: Path,
    tbox_ns: str,
    abox_ns: str,
    phase: Literal["core", "extended"] = "core",
    class_aliases_path: Optional[Path] = None,
    prop_aliases_path: Optional[Path] = None,
) -> None:
    """
    Ontology alignment and validation.

    Phase = "core":
      Produces:
        - triples_aligned.json
        - triples_valid.json
        - triples_invalid.json
        - triples_needs_extension.json

    Phase = "extended":
      Produces:
        - triples_aligned_extended.json
        - final_triples_valid_extended.json
        - triples_invalid_extended.json
    """
    if not tbox_ns.endswith(("#", "/")):
        raise ValueError("tbox_ns must end with '#' or '/'")

    if not abox_ns.endswith(("#", "/")):
        raise ValueError("abox_ns must end with '#' or '/'")

    if phase == "core":
        # Core phase: align raw EDC triples.
        classified_file = run_dir / "classified_triples.json"
        if not classified_file.exists():
            raise FileNotFoundError("classified_triples.json not found")

        data = _read_json(classified_file)
        relational_triples = data.get("relational_triples", [])
        if not relational_triples:
            raise ValueError("No relational_triples found in classified_triples.json")

        triples = [
            {"subject": s, "relation": p, "object": o}
            for s, p, o in relational_triples
        ]

    else:
        # Extended phase: align post-reuse triples (canonicalized).
        after_reuse_file = run_dir / "triples_needs_extension_after_reuse.json"
        core_valid_file = run_dir / "triples_valid.json"
        core_invalid_file = run_dir / "triples_invalid.json"

        if not after_reuse_file.exists():
            raise FileNotFoundError("triples_needs_extension_after_reuse.json not found")

        after_reuse = _read_json(after_reuse_file).get("triples", [])
        core_triples = []
        provenance_map = {}

        if core_valid_file.exists():
            core_valid = _read_json(core_valid_file).get("triples", [])
            core_triples.extend(core_valid)

        if core_invalid_file.exists():
            core_invalid = _read_json(core_invalid_file).get("triples", [])
            core_triples.extend(core_invalid)

        # Build one canonical triple list (deduped by SPO).
        triples = []
        seen = set()

        def _add_triple(t: Dict[str, Any]) -> None:
            key = (t.get("subject"), t.get("relation"), t.get("object"))
            if key in seen:
                return
            seen.add(key)
            triples.append(
                {
                    "subject": t["subject"],
                    "relation": t["relation"],  # reused predicate (hasOrigin, etc.)
                    "object": t["object"],
                }
            )

        for t in core_triples:
            key = (t.get("subject"), t.get("relation"), t.get("object"))
            provenance_map[key] = {
                "original_relation": t.get("original_relation"),
                "resolution": t.get("resolution"),
                "subject_swapped": t.get("subject_swapped"),
            }
            _add_triple(t)

        for t in after_reuse:
            key = (t.get("subject"), t.get("relation"), t.get("object"))
            if key not in provenance_map:
                provenance_map[key] = {
                    "original_relation": t.get("original_relation"),
                    "resolution": t.get("resolution"),
                    "subject_swapped": t.get("subject_swapped"),
                }
            _add_triple(t)

        if not triples:
            raise ValueError("No triples found for extended alignment")

    # Load aliases (optional).
    class_aliases = {}
    prop_aliases = {}

    if class_aliases_path and class_aliases_path.exists():
        class_aliases = _read_json(class_aliases_path)

    if prop_aliases_path and prop_aliases_path.exists():
        prop_aliases = _read_json(prop_aliases_path)

    # Build ontology index.
    index = build_ontology_index(str(ontology_path))

    # Align and validate.
    results = align_triples(
        triples=triples,
        index=index,
        tbox_ns=tbox_ns,
        abox_ns=abox_ns,
        class_aliases=class_aliases,
        prop_aliases=prop_aliases,
        mint_individuals=True,
    )

    aligned = results_to_json(results)
    if phase == "extended":
        for t in aligned:
            key = (t.get("subject"), t.get("relation"), t.get("object"))
            prov = provenance_map.get(key)
            if not prov:
                continue
            if prov.get("original_relation"):
                t["original_relation"] = prov["original_relation"]
            if prov.get("resolution") is not None:
                t["resolution"] = prov["resolution"]
            if prov.get("subject_swapped") is not None:
                t["subject_swapped"] = prov["subject_swapped"]

    # Split by final decision.
    valid = [t for t in aligned if t["status"] == "valid"]
    invalid = [t for t in aligned if t["status"] == "invalid"]
    needs_extension = [t for t in aligned if t["status"] == "needs_extension"]

    # Validation reason statistics.
    validation_errors = Counter(
        t["reason"] for t in invalid if t.get("reason")
    )

    # Ontology hash (reproducibility).
    ontology_hash = hashlib.sha256(
        ontology_path.read_bytes()
    ).hexdigest()

    # Phase-aware filenames.
    suffix = "" if phase == "core" else "_extended"

    aligned_file = run_dir / f"triples_aligned{suffix}.json"
    valid_file = (
        run_dir / "triples_valid.json"
        if phase == "core"
        else run_dir / "final_triples_valid_extended.json"
    )
    invalid_file = run_dir / f"triples_invalid{suffix}.json"
    needs_ext_file = (
        run_dir / "triples_needs_extension.json"
        if phase == "core"
        else None
    )

    _write_json(
        aligned_file,
        {
            "run_id": run_dir.name,
            "phase": f"ontology_alignment_and_validation_{phase}",
            "method": (
                "Ontology-driven alignment with subclass-aware domain/range "
                "and class disjointness validation"
            ),
            "ontology_path": str(ontology_path),
            "ontology_hash": ontology_hash,
            "tbox_ns": tbox_ns,
            "abox_ns": abox_ns,
            "counts": {
                "total": len(aligned),
                "valid": len(valid),
                "invalid": len(invalid),
                "needs_extension": len(needs_extension),
            },
            "validation_errors": dict(validation_errors),
            "triples": aligned,
        },
    )

    _write_json(
        valid_file,
        {
            "run_id": run_dir.name,
            "subset": "valid",
            "phase": phase,
            "triples": valid,
        },
    )

    _write_json(
        invalid_file,
        {
            "run_id": run_dir.name,
            "subset": "invalid",
            "phase": phase,
            "triples": invalid,
        },
    )

    if needs_ext_file:
        _write_json(
            needs_ext_file,
            {
                "run_id": run_dir.name,
                "subset": "needs_extension",
                "phase": phase,
                "triples": needs_extension,
            },
        )

    print(f"Alignment complete (phase={phase})")
    print(f"  - {aligned_file}")
    print(f"  - {valid_file} ({len(valid)})")
    print(f"  - {invalid_file} ({len(invalid)})")
    if needs_ext_file:
        print(f"  - {needs_ext_file} ({len(needs_extension)})")
