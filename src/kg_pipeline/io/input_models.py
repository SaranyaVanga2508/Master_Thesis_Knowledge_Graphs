from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional, Literal, Dict, Any


@dataclass
class InputPackage:
    run_id: str
    modality: Literal["text", "image"]
    source: str
    created_at: str

    text: Optional[str] = None
    image_path: Optional[str] = None

    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        # Basic modality checks.
        if self.modality == "text" and not self.text:
            raise ValueError("Text modality requires non-empty text")

        if self.modality == "image" and not self.image_path:
            raise ValueError("Image modality requires a valid image_path")
