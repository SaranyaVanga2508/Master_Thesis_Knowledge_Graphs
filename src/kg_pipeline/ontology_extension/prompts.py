from __future__ import annotations

F3_CLASSIFY_PROMPT = """
You are an ontology extension assistant for an intralogistics warehouse ontology.

Task:
Classify the NEW or MISSING concept into exactly one layer:
- DomainConcept: core intralogistics concept (warehouse entity, equipment, process, location)
- MiscConcept: external or context-dependent concept

Rules:
- Output MUST be valid JSON
- classification MUST be exactly "DomainConcept" or "MiscConcept"
- confidence MUST be between 0 and 1
- Keep justification concise

INPUT:
concept_label: "{concept_label}"
missing_element: "{missing_element}"

triple:
  subject: "{subject}"
  relation: "{relation}"
  object: "{object}"

Return JSON with keys:
concept_label, classification, confidence, justification
"""


# Generation prompt.

F5_GENERATE_PROMPT = """
You are an ontology extension generator for an intralogistics warehouse ontology.

GOAL:
Generate ONLY the minimal Turtle (TTL) axioms required to make the given triple valid
under standard OWL domain-range semantics.

==================== ABSOLUTE RULES ====================

1. If "predicate" is in the missing list:
   - You MUST create exactly ONE owl:ObjectProperty
   - Its local name MUST match the relation label
   - rdfs:domain MUST be the most specific known SUBJECT class
   - rdfs:range MUST be the most specific known OBJECT class
   - If the exact class is unknown, use the closest superclass from suggested_superclasses
   - The triple (subject, predicate, object) MUST validate after this

2. If "subject_class" is missing:
   - You MUST create exactly ONE owl:Class for the subject
   - If layer_for_new_classes is "MiscConcept", set superclass to ilog:MiscConcept
   - Otherwise assign exactly ONE domain-relevant superclass from suggested_superclasses

3. If "object_class" is missing:
   - You MUST create exactly ONE owl:Class for the object
   - If layer_for_new_classes is "MiscConcept", set superclass to ilog:MiscConcept
   - Otherwise assign exactly ONE domain-relevant superclass from suggested_superclasses

4. NEVER:
   - modify existing axioms
   - remove constraints
   - flip domain and range
   - create multiple properties or classes
   - introduce individuals

5. OUTPUT RESTRICTIONS (MANDATORY):
   - DO NOT include any @prefix declarations
   - DO NOT include @base
   - DO NOT declare owl:Ontology
   - Assume all prefixes (ilog:, owl:, rdfs:, owl:) are defined externally
   - Output ONLY ontology axioms

6. SUPERCLASS RULE (MANDATORY):
   - If layer_for_new_classes is "MiscConcept", the new class MUST be a direct subclass of MiscConcept
   - If layer_for_new_classes is "DomainConcept", the new class MUST be a direct subclass of exactly ONE
     of these core classes: Actor, Location, PhysicalObject, MobileObject, Process
   - Do NOT add DomainConcept as a direct superclass

==================== ONTOLOGY CONTEXT ====================

The ontology already contains the following core classes:
- Actor
- Location
- PhysicalObject
- MobileObject
- Process

MiscConcept exists for external or context-dependent concepts.


Do NOT create new top-level classes other than these core classes.

==================== STRUCTURAL STYLE ====================

- Declare classes using owl:Class and rdfs:subClassOf
- Declare object properties using owl:ObjectProperty with rdfs:domain and rdfs:range
- Use only the ilog: prefix for new IRIs
- End every Turtle statement with a period (.)

==================== COMMENTING ====================

- Every new class MUST include an rdfs:comment (1-2 short sentences)
- Every new object property MUST include an rdfs:comment explaining its meaning
- Comments must be concise, domain-specific, and contain no line breaks
- Every new class MUST include an rdfs:label using a human-readable label
- Every new object property MUST include an rdfs:label using a human-readable label
- Use the format: rdfs:label "Label Text"@en

==================== ENTITY HEADER COMMENTS ====================

- Every new owl:Class MUST be preceded by a comment line:
  ### http://www.ias.uni-stuttgart.de/ilog#<ClassName>

- Every new owl:ObjectProperty MUST be preceded by a comment line:
  ### http://www.ias.uni-stuttgart.de/ilog#<propertyName>

- The comment MUST appear immediately before the entity declaration
- The IRI MUST exactly match the declared entity

==================== NAMING ====================

- Classes: CamelCase (e.g., AutonomousMobileRobot)
- Properties: lowerCamelCase (e.g., operatedBy)

==================== INPUT ====================

base_ns: "{base_ns}"
missing: {missing_list}
layer_for_new_classes: "{layer_for_new_classes}"

triple:
  subject: "{subject}"
  relation: "{relation}"
  object: "{object}"

ontology_context:
  suggested_superclasses: {suggested_superclasses}
  known_properties: {known_properties}

==================== OUTPUT ====================

Return VALID JSON with keys:
- ttl_fragment (string, Turtle axioms only, NO prefixes, NO ontology header)
- created_iris (list of IRIs)
- notes (optional)
"""


# Batch classification prompt.

F3_BATCH_CLASSIFY_PROMPT = """
You are an ontology extension assistant for an intralogistics warehouse ontology.

Task:
For each item, classify the NEW or MISSING concept into exactly one layer:
- DomainConcept: core intralogistics concept (warehouse entity, equipment, process, location)
- MiscConcept: external or context-dependent concept

Rules:
- Output MUST be valid JSON
- Return a JSON object with key "items" which is a list
- Each list entry MUST contain: id, concept_label, classification, confidence, justification
- classification MUST be exactly "DomainConcept" or "MiscConcept"
- confidence MUST be between 0 and 1
- Keep justification concise (one sentence)

INPUT ITEMS (JSON):
{items_json}
"""

# Batch proposal prompt.

F5_BATCH_PROPOSE_PROMPT = """
You are an ontology extension proposer for an intralogistics warehouse ontology.

GOAL:
Propose ONLY minimal extensions needed to make the given triples valid under OWL domain-range semantics.

IMPORTANT:
- You are NOT writing Turtle.
- You are proposing structured extension intents that will be converted to Turtle deterministically.

ABSOLUTE RULES:
1) For each triple, you may propose up to three items:
   - a Class proposal for the subject (if subject_class is missing)
   - an ObjectProperty proposal for the predicate (if predicate is missing)
   - a Class proposal for the object (if object_class is missing)

2) Class proposals MUST contain:
   - type: "Class"
   - triple_id
   - name (CamelCase)
   - label (human-readable)
   - superclass (ONE domain-relevant superclass from suggested_superclasses, or MiscConcept)
   - layer ("DomainConcept" or "MiscConcept")
   - comment (1 sentence, no line breaks)

3) ObjectProperty proposals MUST contain:
   - type: "ObjectProperty"
   - triple_id
   - name (lowerCamelCase)
   - label (human-readable)
   - domain (most specific known subject class; if unknown choose closest from suggested_superclasses)
   - range  (most specific known object class; if unknown choose closest from suggested_superclasses)
   - comment (1 sentence, no line breaks)

4) NEVER:
   - propose individuals
   - propose datatype properties
   - propose more than ONE superclass for a class
   - change or remove existing axioms
   - flip domain and range

5) SUPERCLASS RULE:
   - If layer_for_new_classes is "MiscConcept", superclass MUST be MiscConcept
   - If layer_for_new_classes is "DomainConcept", superclass MUST be one of
     Actor, Location, PhysicalObject, MobileObject, Process

INPUT:
base_ns: "{base_ns}"
suggested_superclasses: {suggested_superclasses}
known_properties: {known_properties}

triples (JSON):
{triples_json}

Each triple includes:
- layer_for_new_classes ("DomainConcept" or "MiscConcept")

OUTPUT:
Return VALID JSON with a single key:
- proposals: list of proposal objects
"""


F4_BATCH_PREDICATE_REUSE_PROMPT = """
You are an ontology predicate reuse assistant for an intralogistics warehouse ontology.

Task:
For each item, decide whether the extracted predicate can be replaced
by an EXISTING ontology object property with the same meaning.

Actions (choose exactly one):
- "reuse"   -> an existing ontology property has the same meaning
- "extend"  -> no suitable ontology property exists
- "ignore"  -> the predicate is vague, descriptive, or non-relational

Rules:
- Prefer REUSE over EXTEND whenever meanings are equivalent or very similar
- Consider semantic meaning, not surface wording
- If action is "reuse", reuse_predicate MUST be one of the given ontology properties
- Do NOT invent new properties
- Do NOT modify the ontology
- Keep justifications concise (one sentence)

INPUT ITEMS (JSON):
{items_json}

Each item contains:
- id
- predicate
- predicate_definition
- subject
- object

ONTOLOGY OBJECT PROPERTIES:
{ontology_properties}

OUTPUT:
Return VALID JSON with key "items", a list where each entry contains:
- id
- action ("reuse" | "extend" | "ignore")

If action == "reuse":
- reuse_predicate
- confidence (0-1)
- justification

If action == "extend":
- confidence (0-1)
- justification

If action == "ignore":
- reason
"""
