from __future__ import annotations

import json
import secrets
import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional, List

from .input_models import InputPackage


DEFAULT_RUNS_DIR = Path("outputs") / "kg_runs"


def _make_run_id() -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    rnd = secrets.token_hex(2)  # 4 hex chars
    return f"{ts}_{rnd}"


def _now_iso() -> str:
    # Naive ISO is fine for now; later we can include timezone.
    return datetime.now().isoformat(timespec="seconds")


def create_from_text(
    text: str,
    scenario: Optional[str] = None,
    tags: Optional[List[str]] = None,
    runs_dir: Path = DEFAULT_RUNS_DIR,
    experiment: str = "baseline_text",
) -> InputPackage:
    if text is None or not text.strip():
        raise ValueError("Text input is empty.")

    # Normalize whitespace lightly.
    normalized = " ".join(text.split())

    run_id = _make_run_id()
    run_dir = runs_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    # Write input.txt.
    (run_dir / "input.txt").write_text(normalized, encoding="utf-8")

    pkg = InputPackage(
        run_id=run_id,
        modality="text",
        source="cli_text",
        created_at=_now_iso(),
        text=normalized,
        image_path=None,
        metadata={
            "scenario": scenario,
            "tags": tags or [],

            # Provenance.
            "scene_text_source": "human_text",
            "text_length": len(normalized),

            # Evaluation/experiments.
            "experiment": experiment,
        }
    )

    # Write input.json.
    (run_dir / "input.json").write_text(
        json.dumps(pkg.__dict__, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    # Write meta.json (optional but useful).
    meta = {
        "run_id": run_id,
        "created_at": pkg.created_at,
        "runs_dir": str(runs_dir),
        "scenario": scenario,
        "tags": tags or [],
    }
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    return pkg


def create_from_image(
    image_path: Path,
    scenario: Optional[str] = None,
    tags: Optional[List[str]] = None,
    runs_dir: Path = DEFAULT_RUNS_DIR,
    experiment: str = "baseline_image",

) -> InputPackage:
    if not image_path.exists():
        raise ValueError(f"Image file does not exist: {image_path}")

    if image_path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise ValueError("Unsupported image format")

    run_id = _make_run_id()
    run_dir = runs_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    # Copy the image into the run folder.
    dst = run_dir / f"input{image_path.suffix.lower()}"
    shutil.copy(image_path, dst)

    pkg = InputPackage(
        run_id=run_id,
        modality="image",
        source="cli_image",
        created_at=_now_iso(),
        text=None,
        image_path=str(dst),
        metadata={
            "scenario": scenario,
            "tags": tags or [],

            # Image info.
            "image_ext": image_path.suffix.lower(),
            "file_size_bytes": dst.stat().st_size,

            # Scene text provenance (filled later).
            "scene_text_source": None,

            # VLM metadata (filled later).
            "vlm_model": None,
            "vlm_prompt_version": None,

            # Evaluation/experiments.
            "experiment": experiment,
        }
    )

    (run_dir / "input.json").write_text(
        json.dumps(pkg.__dict__, indent=2),
        encoding="utf-8",
    )

    meta = {
        "run_id": run_id,
        "created_at": pkg.created_at,
        "scenario": scenario,
        "tags": tags or [],
        "source_image": str(image_path),
    }
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    return pkg
