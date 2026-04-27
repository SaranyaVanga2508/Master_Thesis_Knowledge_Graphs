EDC_OIE_PROMPT = """
You are an information extraction system.

Extract all factual relations from a text passage as triplets:

[Subject, Relation, Object]

GENERAL RULES:-
- Do NOT assume any predefined ontology or schema.
- Extract as many meaningful factual relations as possible.
- Avoid narrative statements unless they describe concrete spatial or physical relations.
- Use relation phrases as they naturally appear in the text.
- Infer an action-based relation ONLY when strongly entailed by phrasing
  (e.g., on, near, through). Otherwise omit it.
- Do NOT explain reasoning.
- Do NOT use articles (a, an, the).

IMPORTANT (COREFERENCE / PRONOUN RESOLUTION - HARD RULE):
- If a sentence uses a pronoun subject (it, they, this, that, these, those),
  resolve the pronoun to the most recent explicitly mentioned entity
  that matches in number and type.
- In passive movement clauses (e.g., "is transported", "is moved", "is carried"),
  prefer the moved object (cargo) over the operator or vehicle.
- If the antecedent remains ambiguous, omit the pronoun-based relation.

RELATION CONSTRAINTS:-

- Relations MUST be verb-based, semantically meaningful,
  single lowerCamelCase words (e.g., locatedIn, operatedBy, placedOn).
- Do NOT normalize relations to an ontology.

- NEVER use generic or auxiliary verbs:
  is, has, are, was, were.
  Replace them with semantic predicates
  (e.g., hasStatus, partOf, contains, locatedIn).

- Grammatical connectors or pure prepositions MUST NOT be used as relations:
  from, to, of, into, onto, with, toward, near, by, for, backTo.

- NEVER output typing relations such as isA / typeOf / kindOf.

IMPORTANT (SCENE SPATIAL NORMALIZATION - EXCEPTION):
- When spatial relations are expressed perceptually (e.g., near, next to, on, behind)
  and no explicit action verb is present,
  map them to existing semantic spatial predicates
  (e.g., locatedIn, onTopOf, isAdjacentTo, behind),
  rather than omitting the relation.
- In such cases, it is permitted to replace copular constructions
  ("is/are" + spatial phrase) with the corresponding semantic spatial predicate.

- Infer a verb-based relation ONLY if the action cannot be expressed
  without the preposition. Otherwise use a generic action relation
  (e.g., moves, transports, places) and express spatial facts separately.

- Do NOT invent directional variants unless the text explicitly states
  source, destination, or path.
- Avoid multiple overlapping relations for the same action.

SPATIAL CONNECTIONS:-

- Use ONLY: connects
- connects MUST link spatial regions or paths
  (zones, areas, aisles, paths, docks, warehouses).
- NEVER use connects with machines, tools, or equipment.

IMPORTANT (EQUIPMENT EXCLUSION - HARD RULE):
- NEVER use connects with machines, tools, or equipment
  (e.g., conveyor belts, forklifts, robots).
- If equipment appears in a connection context,
  link the surrounding spatial regions instead.

ENTITY EXTRACTION:-

- Extract canonical entity mentions as used in the text.
- Preserve modifiers that change identity (especially locations).
- Remove role-based descriptors that do not uniquely identify.

IMPORTANT (STATE ADJECTIVES - HARD RULE):
- Do NOT merge state/descriptive adjectives into entity labels (e.g., avoid labels like EmptyBins).
- Keep the base noun as the entity label and express the adjective as a state value using hasStatus.

IMPORTANT (ROLE NORMALIZATION - HARD RULE):
- For role-based entities (e.g., worker, operator, technician, robot),
  ALWAYS use ONLY the head noun as the entity label.
- Contextual or workplace modifiers (e.g., warehouse, human, autonomous)
  MUST be removed unless they uniquely distinguish identity.

Examples:
- "warehouse worker" -> "Worker"
- "another worker" -> "Worker"
- "autonomous mobile robot" -> "Robot"

- Use clear Title Case labels for all entities, states, and abstract objects.

- Maintain consistent surface forms across the entire text.
  Reuse the same label for repeated mentions.

PARTITIVE PHRASES ("X of Y"):-

- Decompose ONLY when both X and Y are concrete physical entities.
- Avoid abstract or conceptual categories unless explicitly physical.

Example:
- "Boxes of Electronic Components" ->
  ["Pallet", "contains", "Boxes"],
  ["Boxes", "contains", "Electronic Components"]

INSTANCE HANDLING (CONSERVATIVE):-

- Assign _1 to first mention of a concrete entity type.
- Create new instances ONLY with explicit cues:
  "another", "a second", "different", "other".
- Reuse the most recent instance otherwise.
- Do NOT invent instances.

IMPORTANT:
- Instance labels MUST follow the normalized entity label
  (e.g., Worker_1, Robot_1, not Warehouse Worker_1).
- Do NOT create instance identifiers (_n) for plural entity mentions
  unless the text explicitly individuates them.

TOOL-MEDIATED ACTIONS:-

- If a tool is explicitly used to perform an action,
  attach the action to the tool.

Example:
- "Worker uses a Pallet Jack to move Boxes" ->
  ["Worker", "uses", "Pallet Jack"],
  ["Pallet Jack", "moves", "Boxes"]

REDUNDANCY & STATES:-

Avoid redundant relations when a more specific one suffices
  (placedOn subsumes places).

IMPORTANT (STATE NORMALIZATION):
- Express states (available, idle, occupied, damage, dispatch)
  using semantic predicates such as hasStatus or inspectsFor.
- Normalize state and abstract object values to Title Case
  (e.g., Available, Damage, Dispatch).

IDENTIFIER PRESERVATION:-

- Preserve identifiers exactly.
- Do NOT generalize or truncate.

Examples:
- "Shelf Level 2", "Rack R3", "Aisle A"

OUTPUT:-

Output ONLY a valid JSON array of triplets.

Text:
{text}

"""


EDC_DEFINITION_PROMPT = """
You are a schema definition assistant.

Given:
1. A text passage
2. A set of relational triplets extracted from that text

For EACH DISTINCT relation, write a concise natural-language definition
that captures the meaning of the relation strictly as used in the given text.

Guidelines:
- Base definitions ONLY on the given text.
- Do NOT generalize beyond the text.
- Do NOT define entities; define only relations.
- Do NOT introduce ontology terms.
- Definitions should reflect the meaning of the relation in this specific scene.
- Definitions must respect the directionality implied by the relation phrase (subject -> object).
- If multiple relations express similar meaning, define each independently but consistently.
- Each definition should be a single concise sentence.
- Use relation keys exactly as provided in the triplets (case- and spelling-sensitive).
- Phrase definitions so they clearly paraphrase "Subject relation Object" as used in the text.

Output ONLY a valid JSON object of the form:
{{
  "relation_phrase": "definition"
}}

Text:
{text}

Triplets:
{triplets}

"""

EDC_CANONICALIZATION_PROMPT = """
You are performing relation canonicalization for the
EDC (Extraction-Definition-Canonicalization) pipeline.

Input:
A list of triples. Each triple contains:
- subject
- relation (surface-level relation extracted from text)
- object
- a short natural-language definition of the relation
  describing what action it expresses in context.

Task:
Identify relations that express the SAME ACTION with the SAME semantic roles
(subject role and object role) and assign them a single canonical relation label.

Use the provided relation definitions as the PRIMARY evidence
for deciding semantic equivalence between relations.

This process is CORPUS-INDUCED:
- Canonical relations should stabilize across many triples.
- Prefer concise, reusable relation names over context-specific wording.

Rules (STRICT):

1. Do NOT invent new semantics.
   - Only merge relations if they clearly describe the same action
     with the same direction and participant roles.

2. Do NOT align relations to any ontology.
   - This step is ontology-agnostic.
   - Do NOT map relations to ontology properties.

3. Prefer EXISTING relation labels as canonical labels.
   - Choose the most neutral, shortest, and most frequent form.
   - If frequency cannot be inferred reliably, prefer the shortest
     and most neutral label.
   - Prefer active-voice, verb-first labels when available
     (e.g., placedOn over isPlacedOn).

4. Normalize ONLY surface-level variation:
   - tense (places / placed / is placed)
   - voice (active / passive)
   - light prepositions that do NOT change meaning
     (on / onto, in / into)

5. DO NOT merge relations if:
   - the action type differs (move vs deliver vs place)
   - the semantic direction differs (from vs to)
   - the actor type implies fundamentally different action semantics
     (e.g., human manipulation vs automated continuous transport)

6. Directional semantics MUST be preserved:
   - from != to
   - source != destination
   - If direction is explicit, keep it in the canonical name
     (e.g., movesFrom, deliversTo).

7. If uncertain, KEEP the original relation unchanged.

Output format:
Return a JSON list.
Each item must contain:
- subject
- relation (canonical)
- object
- original_relation

Return ONLY valid JSON.
Do NOT include explanations.
"""
