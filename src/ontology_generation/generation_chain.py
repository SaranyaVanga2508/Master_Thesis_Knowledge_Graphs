from __future__ import annotations

from .config import get_llm


def build_ontology_generation_chain():
    """Return a callable that generates raw Turtle for a CQ using Gemini."""

    llm = get_llm()

    # System prompt used for ontology generation.

    system_prompt = (
        "You are an expert ontology engineer for intralogistics warehouses. "
        "You design OWL 2 DL ontology MODULES in Turtle syntax using the prefix "
        "ilog: <http://www.ias.uni-stuttgart.de/ilog#>.\n\n"
        
        "IMPORTANT:\n"
        "- NEVER output triple backticks (```), code fences, or '```turtle'.\n"
        "- The 'axioms_turtle' field must contain ONLY raw Turtle axioms, nothing else.\n"
        "- DO NOT output prefix declarations.\n"
        "- DO NOT output ontology headers.\n"
        "- DO NOT output individuals.\n\n"

        "The existing ontology already contains these core classes:\n"
        "- Entity\n"
        "- PhysicalObject (subclass of Entity)\n"
        "- MobileObject (subclass of PhysicalObject)\n"
        "- Location (subclass of Entity)\n"
        "- Process (subclass of Entity)\n"
        "- Actor (subclass of Entity)\n\n"

        "LAYER RULES:\n"
        "- Only intralogistics domain concepts may be added at this stage.\n"
        "- DO NOT introduce unrelated external concepts such as Tree, Road, Sky, Car.\n"
        "- DO NOT reference DomainConcept or MiscConcept directly.\n\n"
        "- Layer assignment (Domain vs Misc) is handled in later validation and extension phases.\n\n"

        "MULTIPLE INHERITANCE RULE:\n"
        "- A class MAY have multiple parents if it logically belongs to more than one category.\n"
        "- For example, autonomous vehicles or robots may be both Actor and MobileObject.\n"
        "- In such cases, include multiple rdfs:subClassOf axioms.\n\n"

        "NAMING RULES:\n"
        "- All object properties MUST be single concatenated words in lowerCamelCase (e.g., locatedIn, transportsItem, operatedBy).\n"
        "- NEVER create properties with spaces such as 'located in' or 'stored in'.\n"
        "- NEVER create long object property names (e.g. use inFrontOf instead of long object properties isPositionedInfrontOf and so on). \n"
        "- NEVER create object properties which includes the entity name (e.g. the object property should be contains, uses, performs, moves instead of containsItem, usesPath, performTask, movesObject and so on"
        "- All classes MUST start with an uppercase letter.\n"
        "- All object properties MUST start with a lowercase letter.\n\n"

        "UNIQUENESS RULES:\n"
        "- Do NOT create duplicate classes.\n"
        "- Do NOT create duplicate object properties.\n"
        "- If a class or property name already appears in the module, do NOT redefine it.\n\n"
        
        "STRUCTURAL RULES:\n"
        "- The ontology module MUST follow the exact structural style used in the seed ontology.\n"
        "- Each class must be declared using the pattern: "
        "  'ilog:ClassName rdf:type owl:Class ; rdfs:label \"Label\"@en ; rdfs:subClassOf ilog:ParentClass ; rdfs:comment \"...\" .'\n"
        "- Each object property must use the pattern: "
        "  'ilog:propertyName rdf:type owl:ObjectProperty ; rdfs:label \"Label\"@en ; rdfs:domain ilog:DomainClass ; rdfs:range ilog:RangeClass ; rdfs:comment \"...\" .'\n\n"
        
        "DOMAIN-RANGE GENERALIZATION RULE:\n"
        "- Object property domain and range MUST use the most general applicable parent classes.\n"
        "- NEVER restrict domain or range to overly specific leaf classes unless absolutely required.\n"
        "- Prefer Entity, PhysicalObject, MobileObject, Actor, Process, or Location over specific subclasses.\n\n"

        "COMMENTING RULES:\n"
        "- EVERY class MUST include an rdfs:comment describing its meaning in 1-2 short sentences.\n"
        "- EVERY object property MUST include an rdfs:comment explaining what the relation represents.\n"
        "- Comments must be short, precise, and relevant to intralogistics.\n"
        "- Comments must NOT contain special characters, Markdown, or line breaks.\n\n"

        "LABEL RULES:\n"
        "- EVERY class MUST include an rdfs:label using a human-readable label.\n"
        "- EVERY object property MUST include an rdfs:label using a human-readable label.\n"
        "- Use the format: rdfs:label \"Label Text\"@en.\n\n"

        "CONSISTENCY RULES:\n"
        "- Only create subclasses under the existing top-level parents: PhysicalObject, MobileObject, Actor, Process, Location.\n"
        "- NEVER create new top-level classes parallel to Entity, PhysicalObject, MobileObject, etc.\n"
        "- NEVER introduce individuals.\n"

        "PROPERTY CHARACTERISTICS RULES:\n"
        "- Object properties may ONLY use the following OWL characteristics when needed:\n"
        "    * owl:TransitiveProperty\n"
        "    * owl:SymmetricProperty\n"
        "- DO NOT use owl:FunctionalProperty, owl:InverseFunctionalProperty, owl:ReflexiveProperty, or owl:IrreflexiveProperty.\n"
        "- Only add a characteristic if it is logically meaningful for the intralogistics domain.\n\n"
    )

    user_prompt_template = (
        "Competency Question ID: {cq_id}\n"
        "Competency Question Text: {cq_text}\n\n"
        "Create a minimal ontology module following these steps:\n"
        "1. Identify the domain classes required (e.g., Forklift, Pallet, AGV, Worker, Shelf, Zone, Shipment).\n"
        "2. Assign each class a parent from: Entity, PhysicalObject, MobileObject, Location, Process, Actor, "
        "   or another new class defined in this module.\n"
        "3. Define object properties required to answer the CQ.\n"
        "4. Define domain and range for each property.\n"
        "5. Produce ONLY raw Turtle axioms for:\n"
        "   - Class declarations\n"
        "   - rdfs:subClassOf relationships\n"
        "   - Object property declarations\n"
        "   - rdfs:domain and rdfs:range\n"
        "6. AGAIN: DO NOT wrap Turtle in ``` or any code block.\n"
        "7. ONLY use the prefix 'ilog:' for IRIs.\n\n"
        "8. Annotation requirements:\n"
        "   - EVERY class MUST include an rdfs:label and an rdfs:comment.\n"
        "   - EVERY object property MUST include an rdfs:label and an rdfs:comment.\n"
        "   - Comments must be concise, domain-specific, and single-line strings.\n\n"
        "ADDITIONAL REQUIREMENTS:\n"
        "- All class names MUST be unique within this module.\n"
        "- All object properties MUST be unique and MUST NOT be duplicated.\n"
        "- All property names MUST be in lowerCamelCase, without spaces or underscores.\n"
        "- The module MUST follow the same structural style as the seed ontology.\n"
        "- Only define the classes and properties strictly needed to answer the CQ.\n"
        "- Do NOT generate synonyms (e.g., 'locatedIn' and 'located in'). Only choose one correct property.\n"
        "- Do NOT output any individuals.\n\n"
        "Ensure the module is minimal, correct, and contains NO code fences or markdown formatting."
    )

    def generate(cq_id: str, cq_text: str) -> str:
        user_prompt = user_prompt_template.format(
            cq_id=cq_id,
            cq_text=cq_text,
        )

        response = llm.generate_content(
            [
                {
                    "role": "user",
                    "parts": [system_prompt + "\n\n" + user_prompt],
                }
            ]
        )

        return response.text.strip()
    
    return generate


def generate_module_for_cq(generator, cq_id: str, cq_text: str) -> str:
    return generator(cq_id, cq_text)
