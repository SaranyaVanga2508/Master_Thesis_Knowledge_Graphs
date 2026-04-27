from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Set
from shutil import copyfile

from rdflib import Graph, RDF, RDFS, OWL, URIRef, BNode
from rdflib.collection import Collection

from .models import ExtensionCandidate
from .classifier_agent import batch_classify_concepts
from .generator_agent import (
    batch_propose_extensions,
    build_ttl_fragment_for_triple,
)
from .verifier import verify_and_apply_extension, revalidate_triple
from .predicate_reuse_agent import PredicateReuseAgent


# --------------------------------------------------
# JSON helpers
# --------------------------------------------------

def _read_json(path: Path) -> Dict[str, Any]:
    """Read a JSON file and return the parsed object."""
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    """Write a JSON payload to disk."""
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


# --------------------------------------------------
# Ontology context helpers
# --------------------------------------------------

def _local_name(iri: str) -> str:
    """Return the local name from an IRI."""
    if "#" in iri:
        return iri.split("#")[-1]
    return iri.rsplit("/", 1)[-1]


def _normalize_class_label(label: str) -> str:
    """Normalize class labels by stripping instance markers and plurals."""
    # Align instance-like labels (e.g., Forklift_1) and simple plurals to class local name.
    base = label.split("_")[0]
    if base.endswith("ies") and len(base) > 3:
        return base[:-3] + "y"
    if base.endswith(("ches", "shes", "xes", "zes", "ses")) and len(base) > 2:
        return base[:-2]
    if base.endswith("s") and not base.endswith("ss") and len(base) > 1:
        return base[:-1]
    return base


def _swap_classification_record(decisions_by_tid: Dict[str, Dict[str, Any]], tid: str) -> None:
    """Swap subject/object class records in a classification decision."""
    rec = decisions_by_tid.get(tid, {})
    cls = rec.get("classification")
    if not isinstance(cls, dict):
        return
    cls["subject_class"], cls["object_class"] = cls.get("object_class"), cls.get("subject_class")


def _load_ontology_context(ontology_path: Path, base_ns: str) -> Dict[str, List[str]]:
    """Load known classes/properties and suggested superclasses from an ontology."""
    g = Graph()
    g.parse(str(ontology_path), format="turtle")

    classes: Set[str] = set()
    for s in g.subjects(RDF.type, OWL.Class):
        if isinstance(s, URIRef):
            classes.add(f"ilog:{_local_name(str(s))}")

    props: Set[str] = set()
    for s in g.subjects(RDF.type, OWL.ObjectProperty):
        if isinstance(s, URIRef):
            props.add(f"ilog:{_local_name(str(s))}")

    preferred = [
        "ilog:PhysicalObject",
        "ilog:MobileObject",
        "ilog:Location",
        "ilog:Process",
        "ilog:Actor",
    ]
    suggested_superclasses = [x for x in preferred if x in classes]

    return {
        "known_classes": sorted(classes),
        "known_properties": sorted(props),
        "suggested_superclasses": suggested_superclasses,
    }


def _looks_like_class_placeholder(label: str, known_classes: Set[str]) -> bool:
    """Return True if the label already matches a known class IRI."""
    return f"ilog:{label}" in known_classes


def _load_ontology_properties_for_f4(ontology_path: Path) -> List[Dict[str, Any]]:
    """Extract object properties with domains/ranges for predicate reuse."""
    g = Graph()
    g.parse(str(ontology_path), format="turtle")

    props_out: List[Dict[str, Any]] = []

    def _collect_role_members(prop: URIRef, pred: URIRef) -> List[str]:
        members: List[str] = []

        def _add_members(obj) -> None:
            if isinstance(obj, URIRef):
                members.append(_local_name(str(obj)))
                return
            if isinstance(obj, BNode):
                for list_node in g.objects(obj, OWL.unionOf):
                    if not isinstance(list_node, BNode):
                        continue
                    for m in Collection(g, list_node):
                        if isinstance(m, URIRef):
                            members.append(_local_name(str(m)))

        for obj in g.objects(prop, pred):
            _add_members(obj)

        # de-duplicate while preserving order
        return list(dict.fromkeys(members))

    for p in g.subjects(RDF.type, OWL.ObjectProperty):
        if not isinstance(p, URIRef):
            continue

        name = _local_name(str(p))

        comment = ""
        for c in g.objects(p, RDFS.comment):
            comment = str(c)
            break

        doms = _collect_role_members(p, RDFS.domain)
        rang = _collect_role_members(p, RDFS.range)

        props_out.append({
            "name": name,
            "comment": comment,
            "domain": doms,
            "range": rang,
        })

    props_out.sort(key=lambda x: x["name"])
    return props_out


def _extract_created_iris_from_ttl(ttl_fragment: str, base_ns: str) -> List[str]:
    """
    Best-effort extraction of created entity IRIs from a TTL fragment.

    We rely primarily on the '### <IRI>' header comments that are enforced
    by generator_agent._ensure_entity_header_comments(). As a fallback,
    we also parse 'ilog:Name a owl:Class' and 'ilog:name a owl:ObjectProperty'.
    """
    iris: List[str] = []

    # 1) Preferred: header comments
    for line in ttl_fragment.splitlines():
        line = line.strip()
        if line.startswith("### "):
            iri = line.replace("###", "").strip()
            if iri.startswith("http://") or iri.startswith("https://"):
                iris.append(iri)

    # 2) Fallback: ilog:Name a owl:Class / owl:ObjectProperty
    if not iris:
        for m in re.finditer(r"\bilog:([A-Za-z0-9_]+)\s+a\s+owl:(Class|ObjectProperty)\b", ttl_fragment):
            local = m.group(1)
            iris.append(f"{base_ns}{local}")

    # unique, stable order
    seen = set()
    out = []
    for i in iris:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out

# --------------------------------------------------
# NEW: Predicate domain/range lifting (one level up)
# --------------------------------------------------

def _direct_superclass_local_from_fragment(ttl_fragment: str, child_local: str) -> str | None:
    """
    If a class is newly created in the same fragment, prefer lifting using
    its rdfs:subClassOf axiom within the fragment.
    """
    pattern = (
        rf"ilog:{re.escape(child_local)}\s+a\s+owl:Class\s*;"
        rf".*?rdfs:subClassOf\s+ilog:([A-Za-z0-9_]+)\s*;"
    )
    m = re.search(pattern, ttl_fragment, flags=re.DOTALL)
    return m.group(1) if m else None


def _direct_superclass_local_from_core(g_core: Graph, base_ns: str, child_local: str) -> str | None:
    """
    Lift using direct rdfs:subClassOf in the frozen core ontology.
    """
    child = URIRef(f"{base_ns}{child_local}")
    for p in g_core.objects(child, RDFS.subClassOf):
        if isinstance(p, URIRef):
            return _local_name(str(p))
    return None


# Do NOT lift beyond these abstraction classes
# (prevents Location -> Entity and MiscConcept -> Entity)
LIFT_STOP_CLASSES = {
    "Location",
    "PhysicalObject",
    "MobileObject",
    "Actor",
    "Process",
    "MiscConcept",
    "Zone",           # optional but safe if you treat Zone as an abstraction
    "StorageArea",    # optional: only if you consider it an abstraction
}

def _lift_class_one_level(
    *,
    class_local: str,
    ttl_fragment: str,
    g_core: Graph,
    base_ns: str,
) -> str:
    """
    Lift exactly one level up (direct superclass) UNLESS the class is already
    a designated abstraction (Location, PhysicalObject, MiscConcept, ...).

    This ensures:
      Warehouse -> Location
      Wall -> MiscConcept
    but prevents:
      Location -> Entity
      MiscConcept -> Entity
    """

    # Stop condition: already abstract enough
    if class_local in LIFT_STOP_CLASSES:
        return class_local

    lifted = (
        _direct_superclass_local_from_fragment(ttl_fragment, class_local)
        or _direct_superclass_local_from_core(g_core, base_ns, class_local)
        or class_local
    )

    # Additional safety: never lift into generic roots
    if lifted in {"Entity", "DomainConcept"}:
        return class_local

    return lifted


def lift_predicate_domain_range_one_level(
    *,
    ttl_fragment: str,
    g_core: Graph,
    base_ns: str,
) -> str:
    """
    Rewrite rdfs:domain / rdfs:range lines inside owl:ObjectProperty blocks
    to refer to the direct superclass of the mentioned class.

    Example:
      domain Warehouse -> Location
      range Wall -> MiscConcept
    """
    lines = ttl_fragment.splitlines()
    out: List[str] = []
    in_prop = False

    for line in lines:
        stripped = line.strip()

        # Enter object property block
        if re.match(r"^ilog:[A-Za-z0-9_]+\s+a\s+owl:ObjectProperty\s*;", stripped):
            in_prop = True
            out.append(line)
            continue

        if in_prop and ("rdfs:domain" in stripped or "rdfs:range" in stripped):
            # find the first ilog:Class token on the line (the target class)
            m = re.search(r"\bilog:([A-Za-z0-9_]+)\b", stripped)
            if m:
                old_local = m.group(1)
                new_local = _lift_class_one_level(
                    class_local=old_local,
                    ttl_fragment=ttl_fragment,
                    g_core=g_core,
                    base_ns=base_ns,
                )
                line = line.replace(f"ilog:{old_local}", f"ilog:{new_local}")

        out.append(line)

        # Exit property block (your generator ends blocks with '.')
        if in_prop and stripped.endswith("."):
            in_prop = False

    return "\n".join(out)


# --------------------------------------------------
# NEW: Predicate schema adaptation for MiscConcept
# --------------------------------------------------

def _predicate_uri(base_ns: str, local: str) -> URIRef:
    """Build a predicate IRI from a namespace and local name."""
    return URIRef(f"{base_ns}{local}")


def _class_uri(base_ns: str, local: str) -> URIRef:
    """Build a class IRI from a namespace and local name."""
    return URIRef(f"{base_ns}{local}")


def _ontology_has_domain_or_range(
    ontology_file: Path,
    base_ns: str,
    predicate_local: str,
    role: str,          # "domain" or "range"
    target_local: str,  # e.g., "MiscConcept"
) -> bool:
    """Check if a predicate already has the given domain/range in the ontology."""
    g = Graph()
    g.parse(str(ontology_file), format="turtle")

    p = _predicate_uri(base_ns, predicate_local)
    target = _class_uri(base_ns, target_local)
    pred = RDFS.domain if role == "domain" else RDFS.range

    for o in g.objects(p, pred):
        if isinstance(o, URIRef) and str(o) == str(target):
            return True
    return False


def _fragment_has_domain_or_range(
    ttl_fragment: str,
    predicate_local: str,
    role: str,          # "domain" or "range"
    target_local: str,  # e.g., "MiscConcept"
) -> bool:
    """
    Check if the TTL fragment already contains the required axiom.
    This is needed when the predicate itself is newly created in the same fragment.
    """
    pred_kw = "rdfs:domain" if role == "domain" else "rdfs:range"
    # allow both "ilog:pred rdfs:range ilog:MiscConcept ." and inside a property block
    pattern_1 = rf"\bilog:{re.escape(predicate_local)}\s+{pred_kw}\s+ilog:{re.escape(target_local)}\s*\."
    pattern_2 = rf"{pred_kw}\s+ilog:{re.escape(target_local)}\s*;"
    return bool(re.search(pattern_1, ttl_fragment)) or bool(re.search(pattern_2, ttl_fragment))


def _build_schema_extension_fragment(
    base_ns: str,
    predicate_local: str,
    role: str,          # "domain" or "range"
    target_local: str,  # e.g., "MiscConcept"
) -> str:
    """Create a minimal TTL fragment to extend predicate schema."""
    iri = f"{base_ns}{predicate_local}"
    pred = "rdfs:domain" if role == "domain" else "rdfs:range"
    return (
        f"### {iri}\n"
        f"ilog:{predicate_local} {pred} ilog:{target_local} ."
    )

def _property_block_has_misc_domain_or_range(
    ttl_fragment: str,
    predicate_local: str,
    role: str,  # "domain" or "range"
    target_local: str,  # e.g., "MiscConcept"
) -> bool:
    """
    Check whether the owl:ObjectProperty block for predicate_local already
    contains rdfs:domain/range ilog:MiscConcept.
    We only skip adding a standalone schema fragment when MiscConcept is already present.
    """
    block_pattern = rf"(ilog:{re.escape(predicate_local)}\s+a\s+owl:ObjectProperty\s*;.*?\.)"
    m = re.search(block_pattern, ttl_fragment, flags=re.DOTALL)
    if not m:
        return False
    block = m.group(1)
    pattern = rf"rdfs:{role}\s+ilog:{re.escape(target_local)}\s*[;.]"
    return bool(re.search(pattern, block))


def _rewrite_role_to_union_in_fragment(
    ttl_fragment: str,
    predicate_local: str,
    role: str,  # "domain" or "range"
    extra_local: str,  # e.g. "MiscConcept"
) -> tuple[str, bool]:
    """
    Rewrite rdfs:domain/range in a specific predicate block to use owl:unionOf with extra_local.
    Only rewrites simple single-class assignments (ilog:Class) in that block.
    """
    block_pattern = rf"(ilog:{re.escape(predicate_local)}\s+a\s+owl:ObjectProperty\s*;.*?\.)"
    m = re.search(block_pattern, ttl_fragment, flags=re.DOTALL)
    if not m:
        return ttl_fragment, False

    block = m.group(1)

    # If a union is already present for this role in this block, leave as-is.
    if f"rdfs:{role} [ a owl:Class" in block:
        return ttl_fragment, False

    pattern = rf"^(?P<indent>\s*)rdfs:{role}\s+ilog:(?P<base>[A-Za-z0-9_]+)\s*;"
    m = re.search(pattern, block, flags=re.MULTILINE)
    if not m:
        return ttl_fragment, False

    indent = m.group("indent")
    base = m.group("base")
    if base == extra_local:
        return ttl_fragment, False

    union_block = (
        f"{indent}rdfs:{role} [ a owl:Class ;\n"
        f"{indent}    owl:unionOf ( ilog:{base} ilog:{extra_local} )\n"
        f"{indent}] ;"
    )
    new_block = re.sub(pattern, union_block, block, flags=re.MULTILINE)
    ttl_fragment = ttl_fragment.replace(block, new_block, 1)
    return ttl_fragment, True


def _ensure_union_domain_or_range(
    *,
    ontology_file: Path,
    base_ns: str,
    predicate_local: str,
    role: str,          # "domain" or "range"
    extra_local: str,   # e.g., "MiscConcept"
) -> bool:
    """
    Replace existing rdfs:domain/range axioms for predicate_local with a single
    owl:unionOf expression that includes all existing classes + extra_local.
    Returns True if any update was applied.
    """
    g = Graph()
    g.parse(str(ontology_file), format="turtle")

    pred = RDFS.domain if role == "domain" else RDFS.range
    p = URIRef(f"{base_ns}{predicate_local}")
    existing_objs = list(g.objects(p, pred))

    def _members_from_obj(obj) -> Set[URIRef]:
        if isinstance(obj, URIRef):
            return {obj}
        if isinstance(obj, BNode):
            for u in g.objects(obj, OWL.unionOf):
                if isinstance(u, BNode):
                    return {m for m in Collection(g, u) if isinstance(m, URIRef)}
        return set()

    def _remove_rdf_list(list_node: BNode) -> None:
        node = list_node
        while isinstance(node, BNode):
            first = g.value(node, RDF.first)
            rest = g.value(node, RDF.rest)
            if first is not None:
                g.remove((node, RDF.first, first))
            if rest is not None:
                g.remove((node, RDF.rest, rest))
            for s, p, o in list(g.triples((node, None, None))):
                g.remove((s, p, o))
            if rest is None or rest == RDF.nil:
                break
            node = rest

    def _remove_union_bnode(obj: BNode) -> None:
        for list_node in list(g.objects(obj, OWL.unionOf)):
            if isinstance(list_node, BNode):
                _remove_rdf_list(list_node)
            g.remove((obj, OWL.unionOf, list_node))
        g.remove((obj, RDF.type, OWL.Class))
        for s, p, o in list(g.triples((obj, None, None))):
            g.remove((s, p, o))

    members: Set[URIRef] = set()
    for obj in existing_objs:
        members |= _members_from_obj(obj)

    extra = URIRef(f"{base_ns}{extra_local}")
    members.add(extra)

    # Remove existing domain/range statements
    for obj in existing_objs:
        g.remove((p, pred, obj))
        if isinstance(obj, BNode):
            _remove_union_bnode(obj)

    # Add union or single
    if len(members) == 1:
        g.add((p, pred, next(iter(members))))
    else:
        class_expr = BNode()
        list_node = BNode()
        g.add((class_expr, RDF.type, OWL.Class))
        g.add((class_expr, OWL.unionOf, list_node))
        Collection(g, list_node, sorted(members, key=str))
        g.add((p, pred, class_expr))

    g.serialize(destination=str(ontology_file), format="turtle")
    return True


# --------------------------------------------------
# MAIN ORCHESTRATOR
# --------------------------------------------------

def run_ontology_extension(
    *,
    run_dir: Path,
    ontology_path: Path,
    base_ns: str,
) -> None:
    """Run the full ontology extension workflow for a KG run."""
    print("\n=== STEP 4: ONTOLOGY EXTENSION (REUSE-FIRST) ===")
    start_total = time.time()

    needs_path = run_dir / "triples_needs_extension.json"
    if not needs_path.exists():
        raise FileNotFoundError(f"Missing {needs_path}. Run alignment first.")

    # Load predicate definitions from definition phase (optional, but recommended)
    pred_def_path = run_dir / "predicate_definitions.json"
    predicate_definitions: Dict[str, str] = {}
    if pred_def_path.exists():
        predicate_definitions = _read_json(pred_def_path)

    data = _read_json(needs_path)
    triples = data.get("triples", [])
    if not triples:
        print("No triples require ontology extension.")
        _write_ontology_snapshot(run_dir, ontology_path)
        return

    candidates = [ExtensionCandidate.model_validate(t) for t in triples]
    print(f"{len(candidates)} extension candidate(s) found")

    # --------------------------------------------------
    # Create a "working" ontology snapshot for THIS RUN.
    # --------------------------------------------------
    working_ontology = run_dir / "_working_extended.ttl"
    copyfile(ontology_path, working_ontology)

    with working_ontology.open("a", encoding="utf-8") as f:
        f.write("\n\n### ===== AUTO-GENERATED EXTENSIONS (WORKING) =====\n\n")

    # Ontology context from frozen core
    ctx = _load_ontology_context(ontology_path, base_ns)
    known_classes_set = set(ctx["known_classes"])
    known_properties_set = set(ctx["known_properties"])
    suggested_superclasses = ctx["suggested_superclasses"]

    KG_RUNS_DIR = Path("outputs") / "kg_runs"
    SHARED_CACHE_DIR = KG_RUNS_DIR / "_shared"

    # NEW: track entities created during THIS extension run
    created_classes_in_run: Set[str] = set()
    created_predicates_in_run: Set[str] = set()

    # Load frozen core ontology once (used for domain/range lifting)
    g_core = Graph()
    g_core.parse(str(ontology_path), format="turtle")

    # --------------------------------------------------
    # A) Determine missing elements + prefilters
    # --------------------------------------------------
    work_items: List[Dict[str, Any]] = []
    skipped: Dict[str, str] = {}
    candidate_by_tid: Dict[str, ExtensionCandidate] = {}

    decisions_by_tid: Dict[str, Dict[str, Any]] = {}
    warnings: List[Dict[str, Any]] = []

    for idx, c in enumerate(candidates, start=1):
        tid = f"t{idx}"

        missing: List[str] = []
        if c.subject_class_iri is None:
            missing.append("subject_class")
        if c.predicate_iri is None:
            missing.append("predicate")
        if c.object_class_iri is None:
            missing.append("object_class")

        # --------------------------------------------------
        # FIX 2A: reuse classes created earlier in THIS run
        # --------------------------------------------------
        if "subject_class" in missing and f"ilog:{c.subject}" in created_classes_in_run:
            missing.remove("subject_class")

        if "object_class" in missing and f"ilog:{c.object}" in created_classes_in_run:
            missing.remove("object_class")

        decisions_by_tid[tid] = {
            "triple_id": tid,
            "triple": {
                "subject": c.subject,
                "relation": c.relation,
                "object": c.object,
                "original_relation": c.original_relation,
            },
            "confidence": {
                "alignment": c.confidence,
            },
            "needs_extension": {
                "missing": list(missing),
                "reasons": list(c.reason) if isinstance(c.reason, list) else [str(c.reason)],
            },
            "layer_for_new_classes": None,
            "predicate_reuse": {
                "attempted": False,
                "action": "none",
                "reuse_predicate": None,
                "swap": None,
                "justification": None,
                "from_cache": None,
            },
            # NEW: log domain/range adaptation for MiscConcept
            "predicate_schema_extension": {
                "attempted": False,
                "predicate": None,
                "domain_added": False,
                "range_added": False,
            },
            "class_extension": {
                "attempted": False,
                "status": "not_attempted",
                "created_iris": [],
                "ttl_fragment_file": None,
                "verification": None,
            },
            "reuse_revalidation": {
                "attempted": False,
                "status": None,
                "reason": None,
                "checks": None,
            },
            "ontology_extension": {
                "attempted": False,
                "status": "not_attempted",
                "created_iris": [],
                "ttl_fragment_file": None,
                "verification": None,
            },
            "final_status": None,
        }

        if not missing:
            skipped[tid] = "no_missing_elements"
            decisions_by_tid[tid]["final_status"] = "skipped"
            continue

        if "subject_class" in missing and _looks_like_class_placeholder(c.subject, known_classes_set):
            skipped[tid] = "subject_placeholder_grounding_issue"
            decisions_by_tid[tid]["final_status"] = "skipped"
            continue

        if "object_class" in missing and _looks_like_class_placeholder(c.object, known_classes_set):
            skipped[tid] = "object_placeholder_grounding_issue"
            decisions_by_tid[tid]["final_status"] = "skipped"
            continue

        work_items.append({
            "triple_id": tid,
            "candidate": c,
            "missing": missing,
        })
        candidate_by_tid[tid] = c

    if not work_items:
        _finalize_outputs(
            run_dir=run_dir,
            ontology_path=ontology_path,
            working_ontology=working_ontology,
            approved_fragments=[],
            candidates=candidates,
            skipped=skipped,
            resolved_by_reuse=[],
            decisions_by_tid=decisions_by_tid,
        )
        return

    # --------------------------------------------------
    # B) f3' batch class classification
    # --------------------------------------------------
    classify_requests = []
    for wi in work_items:
        c = wi["candidate"]
        tid = wi["triple_id"]

        if "subject_class" in wi["missing"]:
            classify_requests.append({
                "id": f"{tid}:subject_class",
                "concept_label": c.subject,
                "missing_element": "subject_class",
                "subject": c.subject,
                "relation": c.relation,
                "object": c.object,
            })

        if "object_class" in wi["missing"]:
            classify_requests.append({
                "id": f"{tid}:object_class",
                "concept_label": c.object,
                "missing_element": "object_class",
                "subject": c.subject,
                "relation": c.relation,
                "object": c.object,
            })

    classification_map = batch_classify_concepts(items=classify_requests) if classify_requests else {}

    chosen_layer_by_triple: Dict[str, str] = {}
    for wi in work_items:
        tid = wi["triple_id"]
        layers = []

        if f"{tid}:subject_class" in classification_map:
            layers.append(classification_map[f"{tid}:subject_class"]["classification"])
        if f"{tid}:object_class" in classification_map:
            layers.append(classification_map[f"{tid}:object_class"]["classification"])

        chosen_layer_by_triple[tid] = "MiscConcept" if "MiscConcept" in layers else "DomainConcept"
        decisions_by_tid[tid]["layer_for_new_classes"] = chosen_layer_by_triple[tid]

        subj_cls = classification_map.get(f"{tid}:subject_class")
        obj_cls = classification_map.get(f"{tid}:object_class")
        if subj_cls:
            subj_cls = dict(subj_cls)
            subj_cls.pop("confidence", None)
        if obj_cls:
            obj_cls = dict(obj_cls)
            obj_cls.pop("confidence", None)
        decisions_by_tid[tid]["classification"] = {
            "subject_class": subj_cls,
            "object_class": obj_cls,
            "layer_selected": chosen_layer_by_triple[tid],
        }

    # --------------------------------------------------
    # C) f4' predicate reuse (pass 1: only when classes known)
    # --------------------------------------------------
    ontology_props_for_f4 = _load_ontology_properties_for_f4(ontology_path)

    KG_RUNS_DIR = Path("outputs") / "kg_runs"
    SHARED_CACHE_DIR = KG_RUNS_DIR / "_shared"
    PREDICATE_REUSE_CACHE_PATH = SHARED_CACHE_DIR / "predicate_reuse_cache.json"

    reuse_requests_pass1 = []
    for wi in work_items:
        if "predicate" not in wi["missing"]:
            continue

        tid = wi["triple_id"]
        c = wi["candidate"]

        if "subject_class" in wi["missing"] or "object_class" in wi["missing"]:
            decisions_by_tid[tid]["predicate_reuse"]["action"] = "deferred"
            decisions_by_tid[tid]["predicate_reuse"]["justification"] = (
                "Deferred predicate reuse because subject/object classes are missing."
            )
            continue

        if f"ilog:{c.relation}" in known_properties_set:
            continue

        if not c.subject_class_iri or not c.object_class_iri:
            decisions_by_tid[tid]["predicate_reuse"]["action"] = "deferred"
            decisions_by_tid[tid]["predicate_reuse"]["justification"] = (
                "Deferred predicate reuse because subject/object classes are missing."
            )
            continue

        reuse_requests_pass1.append({
            "id": tid,
            "predicate": c.relation,
            "predicate_definition": predicate_definitions.get(c.relation, ""),
            "subject": c.subject,
            "object": c.object,
            "subject_class_iri": c.subject_class_iri,
            "object_class_iri": c.object_class_iri,
        })

        decisions_by_tid[tid]["predicate_reuse"]["attempted"] = True

    reuse_decisions_pass1: Dict[str, Dict[str, Any]] = {}
    if reuse_requests_pass1:
        reuse_agent_pass1 = PredicateReuseAgent(
            ontology_properties=ontology_props_for_f4,
            cache_path=PREDICATE_REUSE_CACHE_PATH,
            ontology_path=ontology_path,
            base_ns=base_ns,
        )
        reuse_decisions_pass1 = reuse_agent_pass1.run(reuse_requests_pass1)

    # --------------------------------------------------
    # D) Apply reuse pass 1 decisions
    # --------------------------------------------------
    after_reuse1_items: List[Dict[str, Any]] = []
    resolved_by_reuse: List[Dict[str, Any]] = []

    for wi in work_items:
        tid = wi["triple_id"]
        c = wi["candidate"]
        missing = list(wi["missing"])

        decision = reuse_decisions_pass1.get(tid)
        if decision and "predicate" in missing:
            decisions_by_tid[tid]["predicate_reuse"].update({
                "action": decision.get("action", "none"),
                "reuse_predicate": decision.get("reuse_predicate"),
                "swap": decision.get("swap"),
                "justification": decision.get("justification") or decision.get("reason"),
                "from_cache": None,
            })

            if decision["action"] == "reuse":
                if decision.get("swap"):
                    c.subject, c.object = c.object, c.subject
                    c.subject_class_iri, c.object_class_iri = (
                        c.object_class_iri,
                        c.subject_class_iri,
                    )
                    _swap_classification_record(decisions_by_tid, tid)
                c.original_relation = c.original_relation or c.relation
                c.relation = decision["reuse_predicate"]
                missing.remove("predicate")
            elif decision["action"] == "ignore":
                missing.remove("predicate")
                decisions_by_tid[tid]["final_status"] = "skipped"
                decisions_by_tid[tid]["final_status_note"] = "predicate_ignored"
                skipped[tid] = "predicate_ignored"

        triple_record = {
            "triple_id": tid,
            "subject": c.subject,
            "relation": c.relation,
            "object": c.object,
            "original_relation": c.original_relation,
            "missing": missing,
            "layer_for_new_classes": chosen_layer_by_triple.get(tid),
        }

        after_reuse1_items.append(triple_record)

        if not missing and decisions_by_tid[tid].get("final_status") is None:
            resolved_by_reuse.append(triple_record)
            decisions_by_tid[tid]["final_status"] = "resolved_by_reuse"

        decisions_by_tid[tid]["triple"].update({
            "subject": c.subject,
            "relation": c.relation,
            "object": c.object,
            "original_relation": c.original_relation,
        })
        decisions_by_tid[tid]["needs_extension"]["missing"] = list(missing)

    # --------------------------------------------------
    # E) Class extension (only missing classes)
    # --------------------------------------------------
    class_payload = [
        {
            "triple_id": it["triple_id"],
            "subject": it["subject"],
            "relation": it["relation"],
            "object": it["object"],
            "missing": [m for m in it["missing"] if m in {"subject_class", "object_class"}],
            "layer_for_new_classes": it["layer_for_new_classes"],
        }
        for it in after_reuse1_items
        if "subject_class" in it["missing"] or "object_class" in it["missing"]
    ]

    class_proposals = []
    if class_payload:
        class_out = batch_propose_extensions(
            base_ns=base_ns,
            triples_payload=class_payload,
            suggested_superclasses=suggested_superclasses,
            known_properties=sorted(list(known_properties_set)),
        )
        class_proposals = class_out.proposals

    approved_fragments: List[str] = []

    fragments_dir = run_dir / "ontology_extension_fragments"
    fragments_dir.mkdir(parents=True, exist_ok=True)

    after_class_items: List[Dict[str, Any]] = []

    for it in after_reuse1_items:
        tid = it["triple_id"]
        c = candidate_by_tid[tid]
        missing = list(it["missing"])

        if decisions_by_tid.get(tid, {}).get("final_status") in {"resolved_by_reuse", "skipped"}:
            after_class_items.append(it)
            continue

        normalized_subject = _normalize_class_label(c.subject)
        normalized_object = _normalize_class_label(c.object)
        raw_subject = c.subject.split("_")[0]
        raw_object = c.object.split("_")[0]

        if "subject_class" in missing and (
            f"ilog:{normalized_subject}" in created_classes_in_run
            or f"ilog:{raw_subject}" in created_classes_in_run
        ):
            chosen = normalized_subject if f"ilog:{normalized_subject}" in created_classes_in_run else raw_subject
            c.subject_class_iri = f"{base_ns}{chosen}"
            missing.remove("subject_class")

        if "object_class" in missing and (
            f"ilog:{normalized_object}" in created_classes_in_run
            or f"ilog:{raw_object}" in created_classes_in_run
        ):
            chosen = normalized_object if f"ilog:{normalized_object}" in created_classes_in_run else raw_object
            c.object_class_iri = f"{base_ns}{chosen}"
            missing.remove("object_class")

        if "subject_class" not in missing and "object_class" not in missing:
            it = {
                "triple_id": tid,
                "subject": c.subject,
                "relation": c.relation,
                "object": c.object,
                "original_relation": c.original_relation,
                "missing": missing,
                "layer_for_new_classes": it["layer_for_new_classes"],
            }
            after_class_items.append(it)
            decisions_by_tid[tid]["needs_extension"]["missing"] = list(missing)
            if not missing:
                decisions_by_tid[tid]["final_status"] = "extended"
            continue

        filtered_proposals = []
        for p in class_proposals:
            if getattr(p, "triple_id", None) != tid:
                continue
            if getattr(p, "type", None) != "Class":
                continue
            if f"ilog:{getattr(p, 'name', '')}" in created_classes_in_run:
                warnings.append({
                    "triple_id": tid,
                    "entity_type": "Class",
                    "entity": f"ilog:{getattr(p, 'name', '')}",
                    "message": "Duplicate class proposal skipped (already created earlier in run).",
                })
                continue
            filtered_proposals.append(p)

        ttl_fragment = build_ttl_fragment_for_triple(
            triple_id=tid,
            proposals=filtered_proposals,
            base_ns=base_ns,
        )

        if not ttl_fragment.strip():
            fallback_parts: List[str] = []
            layer = it.get("layer_for_new_classes") or "DomainConcept"
            superclass = "MiscConcept" if layer == "MiscConcept" else (
                suggested_superclasses[0] if suggested_superclasses else "PhysicalObject"
            )

            if "subject_class" in missing:
                fallback_parts.append(
                    f"### {base_ns}{it['subject']}\n"
                    f"ilog:{it['subject']} a owl:Class ;\n"
                    f"    rdfs:label \"{it['subject']}\"@en ;\n"
                    f"    rdfs:subClassOf ilog:{superclass} ;\n"
                    f"    rdfs:comment \"Auto-generated class for missing subject.\" ."
                )

            if "object_class" in missing:
                fallback_parts.append(
                    f"### {base_ns}{it['object']}\n"
                    f"ilog:{it['object']} a owl:Class ;\n"
                    f"    rdfs:label \"{it['object']}\"@en ;\n"
                    f"    rdfs:subClassOf ilog:{superclass} ;\n"
                    f"    rdfs:comment \"Auto-generated class for missing object.\" ."
                )

            ttl_fragment = "\n\n".join(fallback_parts).strip()

        if not ttl_fragment.strip():
            after_class_items.append(it)
            continue

        frag_file = fragments_dir / f"{tid}.class.ttl"
        frag_file.write_text(ttl_fragment.strip() + "\n", encoding="utf-8")

        decisions_by_tid[tid]["class_extension"]["attempted"] = True
        decisions_by_tid[tid]["class_extension"]["ttl_fragment_file"] = str(frag_file.name)

        verify = verify_and_apply_extension(
            ontology_path=str(working_ontology),
            ttl_fragment=ttl_fragment,
            candidate_triple={
                "subject": it["subject"],
                "relation": it["relation"],
                "object": it["object"],
                "original_relation": it["original_relation"] or it["relation"],
            },
            base_ns=base_ns,
            skip_revalidation=True,
        )

        decisions_by_tid[tid]["class_extension"]["status"] = verify.status
        decisions_by_tid[tid]["class_extension"]["verification"] = verify.model_dump()

        if verify.status == "approved":
            created_iris = _extract_created_iris_from_ttl(ttl_fragment, base_ns)
            decisions_by_tid[tid]["class_extension"]["created_iris"] = created_iris
            for iri in created_iris:
                if iri.startswith(base_ns):
                    created_classes_in_run.add(f"ilog:{_local_name(iri)}")

            with working_ontology.open("a", encoding="utf-8") as f:
                f.write(ttl_fragment.strip())
                f.write("\n\n")

            if "subject_class" in missing and (
                f"ilog:{normalized_subject}" in created_classes_in_run
                or f"ilog:{raw_subject}" in created_classes_in_run
            ):
                chosen = normalized_subject if f"ilog:{normalized_subject}" in created_classes_in_run else raw_subject
                c.subject_class_iri = f"{base_ns}{chosen}"
                missing.remove("subject_class")

            if "object_class" in missing and (
                f"ilog:{normalized_object}" in created_classes_in_run
                or f"ilog:{raw_object}" in created_classes_in_run
            ):
                chosen = normalized_object if f"ilog:{normalized_object}" in created_classes_in_run else raw_object
                c.object_class_iri = f"{base_ns}{chosen}"
                missing.remove("object_class")

        # Update working item after class extension
        it = {
            "triple_id": tid,
            "subject": c.subject,
            "relation": c.relation,
            "object": c.object,
            "original_relation": c.original_relation,
            "missing": missing,
            "layer_for_new_classes": it["layer_for_new_classes"],
        }
        after_class_items.append(it)

        decisions_by_tid[tid]["needs_extension"]["missing"] = list(missing)
        if not missing:
            decisions_by_tid[tid]["final_status"] = "extended"

    # --------------------------------------------------
    # F) Predicate reuse (pass 2: after class extension)
    # --------------------------------------------------
    ontology_props_for_f4_pass2 = _load_ontology_properties_for_f4(working_ontology)
    reuse_requests_pass2 = []

    for it in after_class_items:
        if "predicate" not in it["missing"]:
            continue
        if "subject_class" in it["missing"] or "object_class" in it["missing"]:
            continue

        tid = it["triple_id"]
        if decisions_by_tid[tid]["predicate_reuse"].get("attempted"):
            continue

        c = candidate_by_tid[tid]

        if f"ilog:{c.relation}" in known_properties_set:
            continue

        if not c.subject_class_iri or not c.object_class_iri:
            continue

        reuse_requests_pass2.append({
            "id": tid,
            "predicate": c.relation,
            "predicate_definition": predicate_definitions.get(c.relation, ""),
            "subject": c.subject,
            "object": c.object,
            "subject_class_iri": c.subject_class_iri,
            "object_class_iri": c.object_class_iri,
        })

        decisions_by_tid[tid]["predicate_reuse"]["attempted"] = True

    reuse_decisions_pass2: Dict[str, Dict[str, Any]] = {}
    if reuse_requests_pass2:
        reuse_agent_pass2 = PredicateReuseAgent(
            ontology_properties=ontology_props_for_f4_pass2,
            cache_path=PREDICATE_REUSE_CACHE_PATH,
            ontology_path=working_ontology,
            base_ns=base_ns,
        )
        reuse_decisions_pass2 = reuse_agent_pass2.run(reuse_requests_pass2)

    after_reuse2_items: List[Dict[str, Any]] = []

    for it in after_class_items:
        tid = it["triple_id"]
        c = candidate_by_tid[tid]
        missing = list(it["missing"])

        decision = reuse_decisions_pass2.get(tid)
        if decision and "predicate" in missing:
            decisions_by_tid[tid]["predicate_reuse"].update({
                "action": decision.get("action", "none"),
                "reuse_predicate": decision.get("reuse_predicate"),
                "swap": decision.get("swap"),
                "justification": decision.get("justification") or decision.get("reason"),
                "from_cache": None,
            })

            if decision["action"] == "reuse":
                if decision.get("swap"):
                    c.subject, c.object = c.object, c.subject
                    c.subject_class_iri, c.object_class_iri = (
                        c.object_class_iri,
                        c.subject_class_iri,
                    )
                    _swap_classification_record(decisions_by_tid, tid)
                c.original_relation = c.original_relation or c.relation
                c.relation = decision["reuse_predicate"]
                missing.remove("predicate")
            elif decision["action"] == "ignore":
                missing.remove("predicate")
                decisions_by_tid[tid]["final_status"] = "skipped"
                decisions_by_tid[tid]["final_status_note"] = "predicate_ignored"
                skipped[tid] = "predicate_ignored"

        triple_record = {
            "triple_id": tid,
            "subject": c.subject,
            "relation": c.relation,
            "object": c.object,
            "original_relation": c.original_relation,
            "missing": missing,
            "layer_for_new_classes": it["layer_for_new_classes"],
        }

        after_reuse2_items.append(triple_record)

        if not missing and decisions_by_tid[tid].get("final_status") is None:
            resolved_by_reuse.append(triple_record)
            decisions_by_tid[tid]["final_status"] = "resolved_by_reuse"

        decisions_by_tid[tid]["triple"].update({
            "subject": c.subject,
            "relation": c.relation,
            "object": c.object,
            "original_relation": c.original_relation,
        })
        decisions_by_tid[tid]["needs_extension"]["missing"] = list(missing)

    _write_json(
        run_dir / "triples_needs_extension_after_reuse.json",
        {
            "run_id": run_dir.name,
            "phase": "needs_extension_after_predicate_reuse",
            "triples": after_reuse2_items,
        },
    )

    _write_json(
        run_dir / "triples_resolved_by_reuse.json",
        {
            "run_id": run_dir.name,
            "phase": "resolved_by_predicate_reuse",
            "count": len(resolved_by_reuse),
            "triples": resolved_by_reuse,
        },
    )

    # --------------------------------------------------
    # G) Predicate extension (only remaining predicates)
    # --------------------------------------------------
    triples_payload = [
        {
            "triple_id": it["triple_id"],
            "subject": it["subject"],
            "relation": it["relation"],
            "object": it["object"],
            "missing": it["missing"],
            "layer_for_new_classes": it["layer_for_new_classes"],
        }
        for it in after_reuse2_items
        if it["missing"]
        and "predicate" in it["missing"]
        and "subject_class" not in it["missing"]
        and "object_class" not in it["missing"]
    ]

    proposals = []
    if triples_payload:
        proposal_out = batch_propose_extensions(
            base_ns=base_ns,
            triples_payload=triples_payload,
            suggested_superclasses=suggested_superclasses,
            known_properties=sorted(list(known_properties_set)),
        )
        proposals = proposal_out.proposals

    # --------------------------------------------------
    # H) Schema adaptation for existing predicates (MiscConcept -> unionOf)
    # --------------------------------------------------
    for it in after_reuse2_items:
        tid = it["triple_id"]

        if "predicate" in it["missing"]:
            continue

        predicate_local = it["relation"]

        subj_cls = decisions_by_tid[tid]["classification"].get("subject_class") if "classification" in decisions_by_tid[tid] else None
        obj_cls = decisions_by_tid[tid]["classification"].get("object_class") if "classification" in decisions_by_tid[tid] else None

        subject_is_misc = (
            subj_cls is not None
            and subj_cls.get("classification") == "MiscConcept"
        )
        object_is_misc = (
            obj_cls is not None
            and obj_cls.get("classification") == "MiscConcept"
        )

        if not (subject_is_misc or object_is_misc):
            continue

        decisions_by_tid[tid]["predicate_schema_extension"]["attempted"] = True
        decisions_by_tid[tid]["predicate_schema_extension"]["predicate"] = predicate_local

        if subject_is_misc:
            _ensure_union_domain_or_range(
                ontology_file=Path(working_ontology),
                base_ns=base_ns,
                predicate_local=predicate_local,
                role="domain",
                extra_local="MiscConcept",
            )
            decisions_by_tid[tid]["predicate_schema_extension"]["domain_added"] = True

        if object_is_misc:
            _ensure_union_domain_or_range(
                ontology_file=Path(working_ontology),
                base_ns=base_ns,
                predicate_local=predicate_local,
                role="range",
                extra_local="MiscConcept",
            )
            decisions_by_tid[tid]["predicate_schema_extension"]["range_added"] = True

    # --------------------------------------------------
    # I) Revalidate resolved-by-reuse triples against working ontology
    # --------------------------------------------------
    validated_resolved_by_reuse: List[Dict[str, Any]] = []
    for it in resolved_by_reuse:
        tid = it["triple_id"]
        decisions_by_tid[tid]["reuse_revalidation"]["attempted"] = True
        report = revalidate_triple(
            ontology_path=str(working_ontology),
            candidate_triple={
                "subject": it["subject"],
                "relation": it["relation"],
                "object": it["object"],
                "original_relation": it.get("original_relation") or it["relation"],
            },
            base_ns=base_ns,
        )
        decisions_by_tid[tid]["reuse_revalidation"]["status"] = report.status
        decisions_by_tid[tid]["reuse_revalidation"]["reason"] = report.reason
        decisions_by_tid[tid]["reuse_revalidation"]["checks"] = report.checks

        if report.status == "approved":
            validated_resolved_by_reuse.append(it)
        else:
            decisions_by_tid[tid]["final_status"] = "rejected"

    resolved_by_reuse = validated_resolved_by_reuse

    # --------------------------------------------------
    # J) Verify predicate extensions (transactional, same-run safe)
    # --------------------------------------------------
    for it in after_reuse2_items:
        tid = it["triple_id"]

        if decisions_by_tid.get(tid, {}).get("final_status") in {"resolved_by_reuse", "skipped", "extended"}:
            continue

        if "subject_class" in it["missing"] or "object_class" in it["missing"]:
            continue

        if "predicate" not in it["missing"]:
            continue

        # Filter out class/predicate proposals already created earlier in this run
        if created_classes_in_run or created_predicates_in_run:
            filtered_proposals = []
            for p in proposals:
                if getattr(p, "triple_id", None) != tid:
                    continue
                if getattr(p, "type", None) == "Class":
                    if f"ilog:{getattr(p, 'name', '')}" in created_classes_in_run:
                        warnings.append({
                            "triple_id": tid,
                            "entity_type": "Class",
                            "entity": f"ilog:{getattr(p, 'name', '')}",
                            "message": "Duplicate class proposal skipped (already created earlier in run).",
                        })
                        continue
                if getattr(p, "type", None) == "ObjectProperty":
                    if f"ilog:{getattr(p, 'name', '')}" in created_predicates_in_run:
                        warnings.append({
                            "triple_id": tid,
                            "entity_type": "ObjectProperty",
                            "entity": f"ilog:{getattr(p, 'name', '')}",
                            "message": "Duplicate predicate proposal skipped (already created earlier in run).",
                        })
                        continue
                filtered_proposals.append(p)
            ttl_fragment = build_ttl_fragment_for_triple(
                triple_id=tid,
                proposals=filtered_proposals,
                base_ns=base_ns,
            )
        else:
            ttl_fragment = build_ttl_fragment_for_triple(
                triple_id=tid,
                proposals=proposals,
                base_ns=base_ns,
            )

        # Deterministic fallback: create predicate if still missing from fragment
        predicate_already_created = f"ilog:{it['relation']}" in created_predicates_in_run
        if (
            "predicate" in it["missing"]
            and not predicate_already_created
            and f"ilog:{it['relation']} a owl:ObjectProperty" not in ttl_fragment
        ):
            c = candidate_by_tid.get(tid)
            domain_local = None
            range_local = None
            if c and c.subject_class_iri:
                domain_local = _local_name(c.subject_class_iri)
            if c and c.object_class_iri:
                range_local = _local_name(c.object_class_iri)
            if not domain_local:
                domain_local = suggested_superclasses[0] if suggested_superclasses else "PhysicalObject"
            if not range_local:
                range_local = it["object"]
            pred_local = it["relation"]
            fallback_fragment = (
                f"### {base_ns}{pred_local}\n"
                f"ilog:{pred_local} a owl:ObjectProperty ;\n"
                f"    rdfs:label \"{pred_local}\"@en ;\n"
                f"    rdfs:domain ilog:{domain_local} ;\n"
                f"    rdfs:range ilog:{range_local} ;\n"
                f"    rdfs:comment \"Auto-generated predicate to satisfy missing relation.\" ."
            )
            ttl_fragment = (ttl_fragment.strip() + "\n\n" + fallback_fragment).strip()

        if not ttl_fragment.strip():
            # Deterministic fallback when LLM proposals are missing (predicate only)
            c = candidate_by_tid.get(tid)
            domain_local = _local_name(c.subject_class_iri) if c and c.subject_class_iri else (
                suggested_superclasses[0] if suggested_superclasses else "PhysicalObject"
            )
            range_local = _local_name(c.object_class_iri) if c and c.object_class_iri else it["object"]
            pred_local = it["relation"]
            ttl_fragment = (
                f"### {base_ns}{pred_local}\n"
                f"ilog:{pred_local} a owl:ObjectProperty ;\n"
                f"    rdfs:label \"{pred_local}\"@en ;\n"
                f"    rdfs:domain ilog:{domain_local} ;\n"
                f"    rdfs:range ilog:{range_local} ;\n"
                f"    rdfs:comment \"Auto-generated predicate to satisfy missing relation.\" ."
            )

        if not ttl_fragment.strip():
            decisions_by_tid[tid]["final_status"] = decisions_by_tid[tid]["final_status"] or "unresolved"
            continue

        # --------------------------------------------------
        # NEW: Automatic predicate schema adaptation for MiscConcept
        # - No whitelist
        # - Only add what is needed for this triple
        # --------------------------------------------------
        predicate_local = it["relation"]
        decisions_by_tid[tid]["predicate_schema_extension"]["predicate"] = predicate_local

        subj_cls = decisions_by_tid[tid]["classification"].get("subject_class") if "classification" in decisions_by_tid[tid] else None
        obj_cls = decisions_by_tid[tid]["classification"].get("object_class") if "classification" in decisions_by_tid[tid] else None

        subject_is_misc = (
            subj_cls is not None
            and subj_cls.get("classification") == "MiscConcept"
        )
        object_is_misc = (
            obj_cls is not None
            and obj_cls.get("classification") == "MiscConcept"
        )

        if subject_is_misc or object_is_misc:
            decisions_by_tid[tid]["predicate_schema_extension"]["attempted"] = True

        # DOMAIN addition (subject misc)
        if subject_is_misc:
            ttl_fragment, changed = _rewrite_role_to_union_in_fragment(
                ttl_fragment=ttl_fragment,
                predicate_local=predicate_local,
                role="domain",
                extra_local="MiscConcept",
            )
            if changed:
                decisions_by_tid[tid]["predicate_schema_extension"]["domain_added"] = True

        # RANGE addition (object misc)
        if object_is_misc:
            ttl_fragment, changed = _rewrite_role_to_union_in_fragment(
                ttl_fragment=ttl_fragment,
                predicate_local=predicate_local,
                role="range",
                extra_local="MiscConcept",
            )
            if changed:
                decisions_by_tid[tid]["predicate_schema_extension"]["range_added"] = True

        # NEW: Lift predicate domain/range one level up (pre-verification)
        ttl_fragment = lift_predicate_domain_range_one_level(
            ttl_fragment=ttl_fragment,
            g_core=g_core,
            base_ns=base_ns,
        )

        # Write the ACTUAL verified fragment to file (includes schema adaptation)
        frag_file = fragments_dir / f"{tid}.ttl"
        frag_file.write_text(ttl_fragment.strip() + "\n", encoding="utf-8")

        decisions_by_tid[tid]["ontology_extension"]["attempted"] = True
        decisions_by_tid[tid]["ontology_extension"]["ttl_fragment_file"] = str(frag_file.name)

        verify = verify_and_apply_extension(
            ontology_path=str(working_ontology),
            ttl_fragment=ttl_fragment,
            candidate_triple={
                "subject": it["subject"],
                "relation": it["relation"],
                "object": it["object"],
                "original_relation": it["original_relation"] or it["relation"],
            },
            base_ns=base_ns,
        )

        decisions_by_tid[tid]["ontology_extension"]["status"] = verify.status
        decisions_by_tid[tid]["ontology_extension"]["verification"] = verify.model_dump()

        if verify.status == "approved":
            approved_fragments.append(ttl_fragment)

            created_iris = _extract_created_iris_from_ttl(ttl_fragment, base_ns)
            decisions_by_tid[tid]["ontology_extension"]["created_iris"] = created_iris
            decisions_by_tid[tid]["final_status"] = "extended"

            # NEW: remember created classes for later triples
            for iri in created_iris:
                if iri.startswith(base_ns):
                    created_classes_in_run.add(f"ilog:{_local_name(iri)}")
            # NEW: remember created predicates for later triples
            for m in re.finditer(r"\bilog:([A-Za-z0-9_]+)\s+a\s+owl:ObjectProperty\b", ttl_fragment):
                created_predicates_in_run.add(f"ilog:{m.group(1)}")

            # Append to working ontology so subsequent verifications see it
            with working_ontology.open("a", encoding="utf-8") as f:
                f.write(ttl_fragment.strip())
                f.write("\n\n")
        else:
            decisions_by_tid[tid]["final_status"] = "rejected"

    predicate_only_tids: Set[str] = set()
    for tid, rec in decisions_by_tid.items():
        pr = rec.get("predicate_reuse") or {}
        ce = rec.get("class_extension") or {}
        class_ext_approved = bool(ce.get("attempted") and ce.get("status") == "approved")
        reuse_action = pr.get("action") == "reuse"
        reuse_attempted = pr.get("attempted") is True and reuse_action

        rec["predicate_reuse_only"] = bool(reuse_attempted and not class_ext_approved)

        if rec.get("final_status") == "resolved_by_reuse" and class_ext_approved:
            rec["final_status"] = "extended"
            rec["final_status_note"] = "resolved_by_reuse_included_class_extension"
        if rec.get("final_status") == "resolved_by_reuse" and rec["predicate_reuse_only"]:
            predicate_only_tids.add(tid)

    predicate_only_resolved = [it for it in resolved_by_reuse if it.get("triple_id") in predicate_only_tids]

    # Overwrite predicate-reuse output to align with predicate-only semantics.
    _write_json(
        run_dir / "triples_resolved_by_reuse.json",
        {
            "run_id": run_dir.name,
            "phase": "resolved_by_predicate_reuse",
            "count": len(predicate_only_resolved),
            "triples": predicate_only_resolved,
        },
    )

    for tid, rec in decisions_by_tid.items():
        if rec.get("final_status") is None:
            rec["final_status"] = "unresolved"

    counts = {
        "total_candidates": len(candidates),
        "skipped": sum(1 for d in decisions_by_tid.values() if d.get("final_status") == "skipped"),
        "resolved_by_reuse": sum(1 for d in decisions_by_tid.values() if d.get("final_status") == "resolved_by_reuse"),
        "extended": sum(1 for d in decisions_by_tid.values() if d.get("final_status") == "extended"),
        "rejected": sum(1 for d in decisions_by_tid.values() if d.get("final_status") == "rejected"),
        "unresolved": sum(1 for d in decisions_by_tid.values() if d.get("final_status") == "unresolved"),
    }

    _write_json(
        run_dir / "ontology_extension_decisions.json",
        {
            "run_id": run_dir.name,
            "phase": "ontology_extension",
            "method": "class-first + reuse-pass-1/2 + predicate extension + transactional verification (working ontology snapshot)",
            "inputs": {
                "needs_extension_file": "triples_needs_extension.json",
                "predicate_definitions_file": "predicate_definitions.json" if pred_def_path.exists() else None,
            },
            "outputs": {
                "extended_ontology": "ilog_extended.ttl",
                "working_ontology": "_working_extended.ttl",
                "fragment_dir": str(fragments_dir.name),
            },
            "counts": counts,
            "decisions": list(decisions_by_tid.values()),
            "warnings": warnings,
        },
    )

    out_ont = run_dir / "ilog_extended.ttl"
    copyfile(working_ontology, out_ont)

    try:
        working_ontology.unlink()
    except Exception:
        pass

    print(f"Ontology snapshot written: {out_ont}")
    print(f"\nTotal ontology extension runtime: {time.time() - start_total:.2f}s")


def _finalize_outputs(
    *,
    run_dir: Path,
    ontology_path: Path,
    working_ontology: Path,
    approved_fragments: List[str],
    candidates: List[ExtensionCandidate],
    skipped: Dict[str, str],
    resolved_by_reuse: List[Dict[str, Any]],
    decisions_by_tid: Dict[str, Dict[str, Any]],
) -> None:
    """Write final decision artifacts and copy the extended ontology."""
    for tid, rec in decisions_by_tid.items():
        if rec.get("final_status") is None:
            rec["final_status"] = "skipped"

    counts = {
        "total_candidates": len(candidates),
        "skipped": sum(1 for d in decisions_by_tid.values() if d.get("final_status") == "skipped"),
        "resolved_by_reuse": 0,
        "extended": 0,
        "rejected": 0,
        "unresolved": 0,
    }

    _write_json(
        run_dir / "ontology_extension_decisions.json",
        {
            "run_id": run_dir.name,
            "phase": "ontology_extension",
            "method": "reuse-first + transactional verification (working ontology snapshot)",
            "counts": counts,
            "decisions": list(decisions_by_tid.values()),
        },
    )

    out_ont = run_dir / "ilog_extended.ttl"
    copyfile(ontology_path, out_ont)
    print(f"Ontology snapshot written: {out_ont}")


def _write_ontology_snapshot(
    run_dir: Path,
    ontology_path: Path,
) -> None:
    """Write a snapshot copy of the ontology to the run directory."""
    out_ont = run_dir / "ilog_extended.ttl"
    copyfile(ontology_path, out_ont)
    print(f"Ontology snapshot written: {out_ont}")
