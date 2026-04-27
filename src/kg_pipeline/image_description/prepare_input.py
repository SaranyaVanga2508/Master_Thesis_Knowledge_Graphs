from pathlib import Path

from kg_pipeline.io.input_models import InputPackage
from kg_pipeline.validation.domain_gate import check_intralogistics_domain
from .scene_describer import describe_scene


def ensure_text_representation(pkg: InputPackage) -> InputPackage:
    """
    Ensure every InputPackage has a text description and validate it for domain fit.

    - Text input: use existing text
    - Image input: generate text with a VLM
    - Domain validation runs after text exists
    """
    # Ensure text exists (image -> text if needed).
    if pkg.modality == "image":
        if not pkg.image_path:
            raise ValueError("Image modality requires image_path.")

        if pkg.text is None:
            scene_text = describe_scene(Path(pkg.image_path))
            if scene_text.strip().upper() == "OUT_OF_DOMAIN":
                raise RuntimeError(
                    "scene description is not related to the intralogistics domain"
                )
            pkg.text = scene_text
            pkg.metadata["scene_text_source"] = "vlm_gemini"
            pkg.metadata["vlm_model"] = "gemini-2.5-pro"
            pkg.metadata["scene_text_length"] = len(scene_text)

    if not pkg.text or not pkg.text.strip():
        raise RuntimeError("No scene description available for KG pipeline.")

    # Domain validation gate.
    in_domain, confidence = check_intralogistics_domain(pkg.text)

    pkg.metadata["domain_check"] = {
        "label": "in_domain" if in_domain else "out_of_domain",
        "confidence": confidence,
    }

    if not in_domain:
        raise RuntimeError(
            "scene description is not related to the intralogistics domain"
        )

    return pkg
