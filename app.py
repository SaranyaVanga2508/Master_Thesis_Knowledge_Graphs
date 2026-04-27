from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import List, Optional, Set

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request, send_file
from werkzeug.utils import secure_filename

load_dotenv(override=True)

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from kg_pipeline.io.input_acquisition import create_from_image, create_from_text
from kg_pipeline.main_pipeline import run_pipeline_from_run_id

app = Flask(
    __name__,
    template_folder="web_gui/templates",
    static_folder="web_gui/static",
)

RUNS_DIR = Path("outputs") / "kg_runs"
UPLOADS_DIR = Path("outputs") / "gui_uploads"
ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_RESULTS_EXTS = {".json", ".ttl", ".txt"}
PROTEGE_EXE_NAMES = {"Protege.exe", "Protege.bat", "Protege.cmd"}
CORE_ONTOLOGY_PATH = PROJECT_ROOT / "ontology" / "ilog_core.ttl"
DEFAULT_GRAPHDB_URL = "http://localhost:7200"
MODEL_DICT_PATH = PROJECT_ROOT / "model_dict.json"
DEFAULT_TEXT_MODELS = {
    "Gemini": [
        "gemini-2.5-pro",
        "gemini-2.5-flash",
        "gemini-1.5-pro",
        "gemini-1.5-flash",
    ],
    "OpenAI": [
        "gpt-4o",
        "gpt-4o-mini",
        "gpt-4.1",
        "gpt-4.1-mini",
        "gpt-4.1-nano",
    ],
}
DEFAULT_VISION_MODELS = {
    "Gemini": [
        "gemini-2.5-pro",
        "gemini-2.5-flash",
        "gemini-1.5-pro",
        "gemini-1.5-flash",
    ],
    "OpenAI": [
        "gpt-4o",
        "gpt-4o-mini",
    ],
}


def _load_model_dict() -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    if not MODEL_DICT_PATH.exists():
        return DEFAULT_TEXT_MODELS, DEFAULT_VISION_MODELS
    try:
        data = json.loads(MODEL_DICT_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return DEFAULT_TEXT_MODELS, DEFAULT_VISION_MODELS

    text_models: dict[str, list[str]] = {}
    vision_models: dict[str, list[str]] = {}
    if isinstance(data, dict):
        for provider, config in data.items():
            if not isinstance(config, dict):
                continue
            text = config.get("text_models")
            vision = config.get("vision_models")
            if isinstance(text, list):
                text_models[provider] = [str(item) for item in text]
            if isinstance(vision, list):
                vision_models[provider] = [str(item) for item in vision]

    for provider, models in DEFAULT_TEXT_MODELS.items():
        text_models.setdefault(provider, list(models))
    for provider, models in DEFAULT_VISION_MODELS.items():
        vision_models.setdefault(provider, list(models))

    return text_models, vision_models


TEXT_MODELS, VISION_MODELS = _load_model_dict()


def _list_runs() -> List[str]:
    if not RUNS_DIR.exists():
        return []
    runs = [
        p.name for p in RUNS_DIR.iterdir()
        if p.is_dir() and p.name != "_shared"
    ]
    return sorted(runs, reverse=True)


def _list_result_files(run_id: str) -> List[str]:
    run_dir = RUNS_DIR / run_id
    if not run_dir.exists():
        return []
    files = [
        p.name for p in run_dir.iterdir()
        if p.is_file() and p.suffix in ALLOWED_RESULTS_EXTS
    ]
    return sorted(files)


def _safe_run_file_path(
    run_id: str,
    filename: str,
    allowed_suffixes: Set[str],
) -> Path:
    run_dir = (RUNS_DIR / run_id).resolve()
    candidate = (run_dir / filename).resolve()
    if not str(candidate).startswith(str(run_dir)):
        raise ValueError("Invalid path")
    if candidate.suffix not in allowed_suffixes:
        raise ValueError(f"Only {', '.join(sorted(allowed_suffixes))} files supported")
    return candidate


def _resolve_protege_path() -> Optional[Path]:
    raw = os.getenv("PROTEGE_PATH")
    if not raw:
        return None

    path = Path(raw)
    if path.is_dir():
        for name in PROTEGE_EXE_NAMES:
            candidate = path / name
            if candidate.exists():
                return candidate
        return None

    if path.exists():
        return path

    return None


def _open_in_protege(protege_path: Path, ttl_path: Path) -> None:
    if protege_path.suffix.lower() in {".bat", ".cmd"}:
        subprocess.Popen(["cmd", "/c", str(protege_path), str(ttl_path)])
    else:
        subprocess.Popen([str(protege_path), str(ttl_path)])


def _graphdb_config() -> Optional[tuple[str, str]]:
    url = os.getenv("GRAPHDB_URL", DEFAULT_GRAPHDB_URL).rstrip("/")
    repo = os.getenv("GRAPHDB_REPO")
    if not repo:
        return None
    return url, repo


def _graphdb_import_ttl(ttl_path: Path) -> None:
    config = _graphdb_config()
    if not config:
        raise ValueError("GraphDB not configured. Set GRAPHDB_REPO.")

    url, repo = config
    endpoint = f"{url}/repositories/{repo}/statements"
    data = ttl_path.read_bytes()
    req = urllib.request.Request(
        endpoint,
        data=data,
        method="POST",
        headers={"Content-Type": "text/turtle"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        if resp.status >= 400:
            raise RuntimeError("GraphDB import failed.")


def _normalize_provider(value: Optional[str]) -> str:
    return (value or "").strip()


def _canonical_provider(value: Optional[str]) -> str:
    normalized = _normalize_provider(value)
    if normalized.lower() == "openai":
        return "OpenAI"
    if normalized.lower() == "google":
        return "Gemini"
    if normalized.lower() == "gemini":
        return "Gemini"
    return normalized


def _default_text_model(provider: str) -> str:
    explicit = os.getenv("LLM_TEXT_MODEL")
    if explicit:
        return explicit
    if provider.lower() == "openai":
        return os.getenv("OPENAI_TEXT_MODEL", "gpt-4o-mini")
    return os.getenv("GEMINI_TEXT_MODEL", "gemini-2.5-pro")


def _default_vision_model(provider: str) -> str:
    explicit = os.getenv("LLM_VISION_MODEL")
    if explicit:
        return explicit
    if provider.lower() == "openai":
        return os.getenv("OPENAI_VISION_MODEL", "gpt-4o-mini")
    return os.getenv("GEMINI_VISION_MODEL", "gemini-2.5-pro")


def _merge_selected(
    models: dict[str, list[str]],
    provider: str,
    selected: str,
) -> dict[str, list[str]]:
    merged = {key: list(value) for key, value in models.items()}
    if selected:
        target = merged.setdefault(provider, [])
        if selected not in target:
            target.insert(0, selected)
    return merged


def _apply_llm_env(provider: str, text_model: str, vision_model: str) -> dict[str, Optional[str]]:
    keys = ["LLM_PROVIDER", "LLM_TEXT_MODEL", "LLM_VISION_MODEL"]
    prev = {key: os.environ.get(key) for key in keys}
    if provider:
        os.environ["LLM_PROVIDER"] = provider
    else:
        os.environ.pop("LLM_PROVIDER", None)
    if text_model:
        os.environ["LLM_TEXT_MODEL"] = text_model
    else:
        os.environ.pop("LLM_TEXT_MODEL", None)
    if vision_model:
        os.environ["LLM_VISION_MODEL"] = vision_model
    else:
        os.environ.pop("LLM_VISION_MODEL", None)
    return prev


def _restore_llm_env(previous: dict[str, Optional[str]]) -> None:
    for key, value in previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


@app.get("/")
def index():
    provider = _canonical_provider(os.getenv("LLM_PROVIDER")) or "Gemini"
    text_selected = _default_text_model(provider)
    vision_selected = _default_vision_model(provider)
    return render_template(
        "index.html",
        llm_provider=provider,
        llm_text_model=text_selected,
        llm_vision_model=vision_selected,
        llm_text_models=_merge_selected(TEXT_MODELS, provider, text_selected),
        llm_vision_models=_merge_selected(VISION_MODELS, provider, vision_selected),
    )


@app.get("/api/runs")
def api_runs():
    return jsonify({"runs": _list_runs()})


@app.get("/api/runs/<run_id>/files")
def api_run_files(run_id: str):
    return jsonify({"files": _list_result_files(run_id)})


@app.get("/api/runs/<run_id>/json/<filename>")
def api_run_json(run_id: str, filename: str):
    try:
        path = _safe_run_file_path(run_id, filename, {".json"})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not path.exists():
        return jsonify({"error": "File not found"}), 404
    data = json.loads(path.read_text(encoding="utf-8"))
    return jsonify({"filename": filename, "data": data})


@app.get("/api/runs/<run_id>/raw/<filename>")
def api_run_raw(run_id: str, filename: str):
    try:
        path = _safe_run_file_path(run_id, filename, {".json"})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not path.exists():
        return jsonify({"error": "File not found"}), 404
    data = path.read_text(encoding="utf-8")
    return jsonify({"filename": filename, "text": data})


@app.get("/api/runs/<run_id>/text/<filename>")
def api_run_text(run_id: str, filename: str):
    try:
        path = _safe_run_file_path(run_id, filename, {".txt"})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not path.exists():
        return jsonify({"error": "File not found"}), 404
    data = path.read_text(encoding="utf-8")
    return jsonify({"filename": filename, "text": data})


@app.post("/api/runs/<run_id>/protege")
def api_open_protege(run_id: str):
    payload = request.get_json(silent=True) or {}
    filename = payload.get("filename") or "ilog_extended.ttl"
    if filename != "ilog_extended.ttl":
        return jsonify({"error": "Only ilog_extended.ttl can be opened in Protege here."}), 400

    try:
        path = _safe_run_file_path(run_id, filename, {".ttl"})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not path.exists():
        return jsonify({"error": "File not found"}), 404

    protege_path = _resolve_protege_path()
    if not protege_path:
        return jsonify({
            "error": "Protege not configured. Set PROTEGE_PATH or download Protege.",
        }), 400

    _open_in_protege(protege_path, path)

    return jsonify({"status": "opened", "file": filename})


@app.post("/api/runs/<run_id>/protege-core")
def api_open_protege_core(run_id: str):
    if not CORE_ONTOLOGY_PATH.exists():
        return jsonify({"error": "Core ontology not found"}), 404

    protege_path = _resolve_protege_path()
    if not protege_path:
        return jsonify({
            "error": "Protege not configured. Set PROTEGE_PATH or download Protege.",
        }), 400

    _open_in_protege(protege_path, CORE_ONTOLOGY_PATH)
    return jsonify({"status": "opened", "file": CORE_ONTOLOGY_PATH.name})


@app.post("/api/runs/<run_id>/replace-core")
def api_replace_core(run_id: str):
    payload = request.get_json(silent=True) or {}
    filename = payload.get("filename") or "ilog_extended.ttl"
    if filename != "ilog_extended.ttl":
        return jsonify({"error": "Only ilog_extended.ttl can replace the core ontology."}), 400

    try:
        source_path = _safe_run_file_path(run_id, filename, {".ttl"})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not source_path.exists():
        return jsonify({"error": "File not found"}), 404

    if not CORE_ONTOLOGY_PATH.exists():
        return jsonify({"error": "Core ontology not found"}), 404

    shutil.copyfile(source_path, CORE_ONTOLOGY_PATH)
    return jsonify({"status": "replaced", "file": CORE_ONTOLOGY_PATH.name})


@app.get("/api/runs/<run_id>/download/<filename>")
def api_download_file(run_id: str, filename: str):
    try:
        path = _safe_run_file_path(run_id, filename, {".ttl"})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not path.exists():
        return jsonify({"error": "File not found"}), 404
    return send_file(path, as_attachment=True, download_name=filename)


@app.post("/api/runs/<run_id>/graphdb-import")
def api_graphdb_import(run_id: str):
    payload = request.get_json(silent=True) or {}
    filename = payload.get("filename")
    if not filename:
        return jsonify({"error": "Missing filename"}), 400

    allowed = {"explicit_kg.ttl", "kg_enriched_local_clean.ttl"}
    if filename not in allowed:
        return jsonify({"error": "Only KG TTL files can be imported into GraphDB."}), 400

    try:
        path = _safe_run_file_path(run_id, filename, {".ttl"})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not path.exists():
        return jsonify({"error": "File not found"}), 404

    try:
        _graphdb_import_ttl(path)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except urllib.error.URLError:
        return jsonify({"error": "GraphDB is not reachable. Please install/start GraphDB."}), 400
    except Exception:
        return jsonify({"error": "GraphDB import failed."}), 500

    return jsonify({"status": "imported", "file": filename})


@app.post("/api/run")
def api_run():
    modality = request.form.get("modality")
    if modality not in {"text", "image"}:
        return jsonify({"error": "Invalid modality"}), 400
    replace_extended = (request.form.get("replace_extended_ontology") or "").lower() in {
        "1",
        "true",
        "on",
        "yes",
    }
    provider = _canonical_provider(
        request.form.get("llm_provider")
    ) or _canonical_provider(os.getenv("LLM_PROVIDER")) or "Gemini"
    if provider.lower() not in {"gemini", "openai"}:
        return jsonify({"error": "LLM provider must be Gemini or OpenAI."}), 400
    text_model = (request.form.get("llm_text_model") or "").strip()
    vision_model = (request.form.get("llm_vision_model") or "").strip()

    if modality == "text":
        text_input = (request.form.get("text_input") or "").strip()
        text_file = request.files.get("text_file")
        if not text_input and not text_file:
            return jsonify({"error": "Provide text or a .txt file"}), 400
        if text_input:
            try:
                pkg = create_from_text(text_input, scenario="gui", tags=["gui"])
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
        else:
            raw = text_file.read()
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                return jsonify({"error": "Text file must be UTF-8"}), 400
            try:
                pkg = create_from_text(text, scenario="gui", tags=["gui"])
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
    else:
        image_file = request.files.get("image_file")
        if not image_file or not image_file.filename:
            return jsonify({"error": "Provide an image file"}), 400
        suffix = Path(image_file.filename).suffix.lower()
        if suffix not in ALLOWED_IMAGE_EXTS:
            return jsonify({"error": "Unsupported image format"}), 400
        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        filename = secure_filename(image_file.filename)
        upload_path = UPLOADS_DIR / filename
        image_file.save(upload_path)
        pkg = create_from_image(upload_path, scenario="gui", tags=["gui"])

    def _runner(run_id: str, should_replace: bool, llm_provider: str, llm_text: str, llm_vision: str):
        previous = _apply_llm_env(llm_provider, llm_text, llm_vision)
        try:
            run_pipeline_from_run_id(run_id)
            if should_replace:
                source_path = RUNS_DIR / run_id / "ilog_extended.ttl"
                if source_path.exists() and CORE_ONTOLOGY_PATH.exists():
                    shutil.copyfile(source_path, CORE_ONTOLOGY_PATH)
        except Exception:
            pass
        finally:
            _restore_llm_env(previous)

    threading.Thread(
        target=_runner,
        args=(pkg.run_id, replace_extended, provider, text_model, vision_model),
        daemon=True,
    ).start()
    return jsonify({"run_id": pkg.run_id})


@app.get("/api/runs/<run_id>/status")
def api_run_status(run_id: str):
    status_path = RUNS_DIR / run_id / "status.json"
    if not status_path.exists():
        return jsonify({"run_id": run_id, "state": "pending"}), 200
    data = json.loads(status_path.read_text(encoding="utf-8"))
    return jsonify(data)


if __name__ == "__main__":
    app.run(debug=True)
