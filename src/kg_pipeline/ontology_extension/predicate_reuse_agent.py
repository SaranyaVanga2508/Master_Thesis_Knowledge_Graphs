from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Any, Optional, Set, Tuple

from rdflib import Graph, RDFS, OWL, URIRef

from shared.llm_client import call_llm

from .prompts import F4_BATCH_PREDICATE_REUSE_PROMPT
from .predicate_reuse_cache import PredicateReuseCache
from .json_utils import parse_llm_json
from .models import BatchPredicateReuseOutput


# Predicate reuse agent (f4').

class PredicateReuseAgent:
    """
    Batch predicate semantic reuse agent.

    Decides whether missing predicates can be replaced by existing
    ontology object properties before ontology extension.
    """

    def __init__(
        self,
        *,
        ontology_properties: List[Dict[str, Any]],
        cache_path: Path,
        ontology_path: Path | None = None,
        base_ns: str | None = None,
        llm_model: str | None = None,
    ):
        """Initialize the reuse agent and optional ontology caches."""
        self.ontology_properties = ontology_properties
        self.cache = PredicateReuseCache(cache_path)
        self.llm_model = llm_model
        self.ontology_path = ontology_path
        self.base_ns = base_ns

        # Build fast lookup sets for validation.
        self._known_property_names = {
            p["name"] for p in ontology_properties if "name" in p
        }
        self._property_schema = {
            p["name"]: {
                "domain": p.get("domain", []) or [],
                "range": p.get("range", []) or [],
            }
            for p in ontology_properties
            if "name" in p
        }

        self._graph: Graph | None = None
        self._subclass_cache: Dict[Tuple[str, str], bool] = {}
        self._inverse_map: Dict[str, str] = {}
        if self.ontology_path and self.base_ns:
            g = Graph()
            g.parse(str(self.ontology_path), format="turtle")
            self._graph = g
            self._inverse_map = self._build_inverse_map(g, self.base_ns)

    # ---------------------------------------------------------
    # Public API
    # ---------------------------------------------------------

    def run(
        self,
        items: List[Dict[str, Any]],
    ) -> Dict[str, Dict[str, Any]]:
        """
        items: list of dicts with keys:
          - id
          - predicate
          - predicate_definition
          - subject
          - object

        Returns:
          dict: item_id -> reuse decision
        """

        decisions: Dict[str, Dict[str, Any]] = {}
        to_query: List[Dict[str, Any]] = []

        # -----------------------------------------------------
        # 1) Cache lookup
        # -----------------------------------------------------

        for item in items:
            inverse_decision = self._maybe_inverse_reuse(item)
            if inverse_decision is not None:
                decisions[item["id"]] = inverse_decision
                continue

            cached = self.cache.get(item["predicate"])
            if cached is not None:
                decision = dict(cached)
                if decision.get("action") == "reuse":
                    reuse_pred = decision.get("reuse_predicate")
                    if reuse_pred not in self._known_property_names:
                        decision = {
                            "action": "extend",
                            "confidence": decision.get("confidence"),
                            "justification": (
                                f"Cached reuse predicate '{reuse_pred}' "
                                f"not found in ontology; fallback to extension."
                            ),
                        }
                decision, _ = self._apply_hard_gates(
                    item=item,
                    decision=decision,
                )
                decisions[item["id"]] = decision
            else:
                to_query.append(item)

        # -----------------------------------------------------
        # 2) LLM call (batch) for uncached predicates
        # -----------------------------------------------------

        if to_query:
            item_by_id = {it["id"]: it for it in to_query}
            prompt = F4_BATCH_PREDICATE_REUSE_PROMPT.format(
                items_json=json.dumps(to_query, ensure_ascii=False, indent=2),
                ontology_properties=json.dumps(
                    self.ontology_properties, ensure_ascii=False, indent=2
                ),
            )

            print(">> f4' (batch): Calling LLM for predicate reuse...")
            raw = call_llm(prompt, model_name=self.llm_model)
            print("OK f4' (batch): LLM response received")

            data = parse_llm_json(raw)
            parsed = BatchPredicateReuseOutput.model_validate(data)

            for item in parsed.items:
                result = item.model_dump()

                # Safety check: validate reused predicate.
                if result["action"] == "reuse":
                    reuse_pred = result.get("reuse_predicate")

                    if reuse_pred not in self._known_property_names:
                        # Downgrade to extension if hallucinated
                        result = {
                            "action": "extend",
                            "confidence": result.get("confidence"),
                            "justification": (
                                f"Proposed reuse predicate '{reuse_pred}' "
                                f"not found in ontology; fallback to extension."
                            ),
                        }

                original_item = item_by_id.get(item.id, {})
                result, gated = self._apply_hard_gates(
                    item=original_item,
                    decision=result,
                )

                # find predicate label for caching (may be missing if LLM returns unknown id)
                predicate = self._find_predicate_label(
                    item.id, to_query
                )

                # store in cache
                if not gated and predicate:
                    self.cache.set(predicate, result)
                elif not predicate:
                    print(
                        f"f4' (batch): Unknown id in LLM response: {item.id}. "
                        "Skipping cache write."
                    )

                # store per-item decision
                decisions[item.id] = result

            self.cache.save()

        return decisions

    # ---------------------------------------------------------
    # Helpers
    # ---------------------------------------------------------
    @staticmethod
    def _local_name_from_iri(iri: str) -> str:
        """Extract the local name from an IRI."""
        if "#" in iri:
            return iri.split("#")[-1]
        return iri.rsplit("/", 1)[-1]

    @staticmethod
    def _build_inverse_map(g: Graph, base_ns: str) -> Dict[str, str]:
        """Build a local-name inverse map from owl:inverseOf axioms."""
        inverse_map: Dict[str, str] = {}
        for p, o in g.subject_objects(OWL.inverseOf):
            if not (isinstance(p, URIRef) and isinstance(o, URIRef)):
                continue
            if not (str(p).startswith(base_ns) and str(o).startswith(base_ns)):
                continue
            p_local = PredicateReuseAgent._local_name_from_iri(str(p))
            o_local = PredicateReuseAgent._local_name_from_iri(str(o))
            inverse_map[p_local] = o_local
            inverse_map[o_local] = p_local
        # Manual fallbacks when ontology lacks inverseOf
        inverse_map.update({
            "hasPart": "partOf",
            "partOf": "hasPart",
        })
        return inverse_map

    def _maybe_inverse_reuse(self, item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Attempt reuse via inverse predicate mapping when available."""
        orig = item.get("predicate")
        if not orig:
            return None
        inv = self._inverse_map.get(orig)
        if not inv or inv not in self._known_property_names:
            return None

        decision = {
            "action": "reuse",
            "reuse_predicate": inv,
            "confidence": 1.0,
            "justification": f"Inverse predicate mapping: {orig} <-> {inv}",
            "swap": True,
        }
        decision, gated = self._apply_hard_gates(
            item=item,
            decision=decision,
        )
        if decision.get("action") != "reuse" or gated:
            return None
        return decision


    def _is_subclass(self, child_local: str, parent_local: str) -> bool:
        """Return True if child_local is a subclass of parent_local."""
        if child_local == parent_local:
            return True
        if not self._graph or not self.base_ns:
            return False
        key = (child_local, parent_local)
        if key in self._subclass_cache:
            return self._subclass_cache[key]
        child = URIRef(f"{self.base_ns}{child_local}")
        parent = URIRef(f"{self.base_ns}{parent_local}")
        seen = set([child])
        stack = [child]
        found = False
        while stack:
            cur = stack.pop()
            for sup in self._graph.objects(cur, RDFS.subClassOf):
                if not isinstance(sup, URIRef):
                    continue
                if sup == parent:
                    found = True
                    stack = []
                    break
                if sup not in seen:
                    seen.add(sup)
                    stack.append(sup)
        self._subclass_cache[key] = found
        return found

    def _domain_range_compatible(
        self,
        *,
        predicate: str,
        subject_class_iri: Optional[str],
        object_class_iri: Optional[str],
    ) -> bool:
        """Check predicate domain/range against subject/object classes."""
        schema = self._property_schema.get(predicate)
        if not schema:
            # If schema is missing, do not block reuse here.
            return True

        doms = schema.get("domain", [])
        rngs = schema.get("range", [])

        if doms:
            if not subject_class_iri:
                return False
            subj_local = self._local_name_from_iri(subject_class_iri)
            if not any(self._is_subclass(subj_local, d) for d in doms):
                return False

        if rngs:
            if not object_class_iri:
                return False
            obj_local = self._local_name_from_iri(object_class_iri)
            if not any(self._is_subclass(obj_local, r) for r in rngs):
                return False

        return True


    @staticmethod
    def _bucket_for_predicate(name: str) -> Optional[str]:
        """Assign a predicate to a coarse semantic bucket."""
        n = name.strip().lower()

        buckets = {
            "location": {
                "parks",
                "parkedat",
                "locatedin",
                "locatedatendof",
                "ontopof",
                "movesfrom",
                "movesto",
                "movesalong",
                "moves",
                "movestoward",
                "hasorigin",
                "hasdestination",
                "connects",
                "partof",
            },
            "control_use": {
                "operates",
                "uses",
                "handles",
                "inspects",
                "isinspectedfor",
                "operatedby",
            },
            "transport": {
                "transports",
                "delivers",
                "carries",
                "transportedthrough",
            },
            "containment": {
                "contains",
                "haspart",
            },
            "assignment": {
                "assignedto",
                "hasstatus",
                "preparedfor",
            },
        }

        for bucket, vals in buckets.items():
            if n in vals:
                return bucket
        return None

    def _apply_hard_gates(
        self,
        *,
        item: Dict[str, Any],
        decision: Dict[str, Any],
    ) -> Tuple[Dict[str, Any], bool]:
        """Enforce hard gates for reuse decisions and return gated status."""
        if decision.get("action") != "reuse":
            return decision, False

        reuse_pred = decision.get("reuse_predicate")
        if not reuse_pred:
            return decision, False

        swap = bool(decision.get("swap"))
        subject_iri = item.get("subject_class_iri")
        object_iri = item.get("object_class_iri")
        if swap:
            subject_iri, object_iri = object_iri, subject_iri

        # Gate 1: domain/range compatibility
        if not self._domain_range_compatible(
            predicate=reuse_pred,
            subject_class_iri=subject_iri,
            object_class_iri=object_iri,
        ):
            return {
                "action": "extend",
                "confidence": decision.get("confidence"),
                "justification": (
                    f"Rejected reuse '{item.get('predicate')}'->'{reuse_pred}': "
                    "domain/range incompatible with subject/object classes."
                ),
            }, True

        # Gate 2: predicate bucket compatibility (skip for inverse reuse)
        if not swap:
            orig_bucket = self._bucket_for_predicate(item.get("predicate", ""))
            reuse_bucket = self._bucket_for_predicate(reuse_pred)
            if orig_bucket and reuse_bucket and orig_bucket != reuse_bucket:
                return {
                    "action": "extend",
                    "confidence": decision.get("confidence"),
                    "justification": (
                        f"Rejected reuse '{item.get('predicate')}'->'{reuse_pred}': "
                        f"semantic bucket mismatch ({orig_bucket} vs {reuse_bucket})."
                    ),
                }, True

        return decision, False



    @staticmethod
    def _find_predicate_label(
        item_id: str,
        items: List[Dict[str, Any]],
    ) -> Optional[str]:
        """Find the predicate label for a given item id."""
        for it in items:
            if it["id"] == item_id:
                return it["predicate"]
        return None
