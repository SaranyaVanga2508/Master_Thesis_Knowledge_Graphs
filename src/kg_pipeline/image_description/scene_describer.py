from __future__ import annotations

from pathlib import Path
from shared.llm_client import call_vlm


VLM_PROMPT = """
You are an expert system for understanding real-world scenes.

Task:
If the image is an intralogistics warehouse scene, describe it in a factual
and structured way that is suitable for knowledge graph construction.
If the image is NOT related to intralogistics, respond with exactly:
OUT_OF_DOMAIN

Rules:
- Identify all clearly visible objects (e.g., forklifts, pallets, shelves, racks, boxes, workers, robots, conveyors, zones).
- Use consistent entity names. If multiple similar objects exist, distinguish them (e.g., Forklift_1, Forklift_2; Pallet_1). 
- If an object contains multiple words, do not use underscore between the words. (e.g. RackSystem_1 and NOT Rack_System_1 and so on)
- Describe spatial relations using simple, ontology-friendly phrases when possible, such as:
  located in, stored in, parked at, contains, on top of, beneath, in front of, behind, adjacent to, connects.
- Describe actions ONLY if they are clearly visible.
- Prefer one fact per sentence.
- Do NOT speculate or infer hidden intentions.
- Do NOT use subjective or vague language.

Output:
Produce a single coherent scene description as plain text.
""".strip()


def describe_scene(image_path: Path) -> str:
    """
    Generate a structured textual scene description from an image
    using the configured Vision-Language Model.
    """
    if not image_path.exists():
        raise ValueError(f"Image not found: {image_path}")

    # Load image bytes.
    image_bytes = image_path.read_bytes()
    mime_type = _guess_mime_type(image_path)
    return call_vlm(VLM_PROMPT, image_bytes, mime_type)


def _guess_mime_type(path: Path) -> str:
    """Return the MIME type based on the file extension."""
    suffix = path.suffix.lower()
    if suffix == ".png":
        return "image/png"
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if suffix == ".webp":
        return "image/webp"
    raise ValueError(f"Unsupported image format: {suffix}")
