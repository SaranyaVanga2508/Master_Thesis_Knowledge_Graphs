<div align="center">

# Master Thesis Knowledge Graph Pipeline

<p>
  <img src="https://img.shields.io/badge/python-3.10%2B-blue.svg" />
  <img src="https://img.shields.io/badge/status-research--prototype-orange.svg" />
  <img src="https://img.shields.io/badge/interface-CLI%20%2B%20Flask-brightgreen.svg" />
  <img src="https://img.shields.io/badge/domain-intralogistics-lightgrey.svg" />
</p>

</div>

<p align="center">
Turn text and images into a <strong>reasoning-ready intralogistics knowledge graph</strong>. This pipeline combines <em>ontology generation, extraction, alignment, extension,</em> and <em>inference</em> in one flow, with both <strong>CLI</strong> and <strong>web GUI</strong> support.
</p>

<p align="center">
  <img src="docs/images/system_architecture.png" alt="System Architecture" width="680" />
</p>

## Table of Contents
- [Overview](#overview)
- [Key Features](#key-features)
- [Repository Structure](#repository-structure)
- [Evaluation Inputs](#evaluation-inputs)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Environment Configuration](#environment-configuration)
- [Running The System](#running-the-system)
- [Output Artifacts](#output-artifacts)
- [Troubleshooting](#troubleshooting)
- [Author](#author)
- [License](#license)

## Overview
The pipeline is organized in two major processing blocks:

1. **Ontology generation phase:**
Creates `ontology/ilog_core.ttl` from competency questions and seed ontology fragments.
2. **KG pipeline phase:**
Processes text/image input through extraction, alignment, ontology extension, explicit KG construction, and implicit reasoning.

## Key Features
| Feature | Why it matters |
|---|---|
| **Dual-modality input (text + image)** | Build KG runs from natural language descriptions or uploaded scene images with the same pipeline. |
| **Ontology-first alignment** | Grounds extracted triples against `ilog_core.ttl` first, then re-aligns against extended ontology when needed. |
| **Adaptive ontology extension** | Adds missing concepts and predicates only when core alignment detects coverage gaps. |
| **Reasoning-enriched outputs** | Produces both explicit graph artifacts and cleaned inferred graphs (`kg_enriched_local_clean.ttl`). |
| **Run tracking and reproducibility** | Every run stores `status.json`, `runtime.json`, and intermediate artifacts for debugging and auditability. |
| **Research-to-ops bridge in GUI** | Run, inspect, export, and optionally connect results to [GraphDB](https://www.ontotext.com/products/graphdb/) and [Protege](https://protege.stanford.edu). |

## Repository Structure
```plaintext
.
├── app.py                              # Flask app and GUI APIs
├── run_pipeline_cli.py                 # End-to-end pipeline CLI entrypoint
├── pyproject.toml                      # Project metadata
├── requirements.txt                    # Dependencies
├── model_dict.json                     # Optional GUI model overrides
├── data/
│   └── cqs.yaml                        # Competency questions input
├── ontology/
│   ├── ilog_seed.ttl                   # Seed ontology
│   └── ilog_core.ttl                   # Core ontology (generated/maintained)
├── outputs/
│   ├── ontology_modules/               # Ontology generation artifacts
│   └── kg_runs/                        # Per-run KG outputs
├── web_gui/
│   ├── templates/index.html            # GUI template
│   └── static/                         # GUI JavaScript and CSS
└── src/
    ├── ontology_generation/            # Module generation + validation + merge
    ├── kg_pipeline/                    # Main KG pipeline stages
    └── shared/                         # Shared env/model/namespace utilities
```

## Evaluation Inputs
Evaluation inputs are stored in `docs/Evaluation Inputs/`:
- `input1.txt`, `input2.txt`, `input3.txt`, `input4.txt` (text scenarios)
- `input5.png` (image scenario)

## Prerequisites
- **Python** `>=3.10`
- **One valid LLM provider key**:
  - `GOOGLE_API_KEY` for Gemini
  - `OPENAI_API_KEY` for OpenAI
- **Optional local integrations**:
  - [GraphDB](https://www.ontotext.com/products/graphdb/) instance (for import from GUI)
  - [Protege](https://protege.stanford.edu) installation (for opening TTL files from GUI)

<p align="center">
  <a href="https://www.ontotext.com/products/graphdb/">
    <img src="docs/images/graphdb_logo.png" alt="GraphDB" height="52" />
  </a>
  &nbsp;&nbsp;&nbsp;
  <a href="https://protege.stanford.edu">
    <img src="docs/images/protege_logo.png" alt="Protege" height="52" />
  </a>
</p>

## Installation
**macOS/Linux**:
```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

**Windows (PowerShell)**:
```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -e .
```

## Environment Configuration
Use the template and create your local `.env`:

```bash
cp .env.example .env
```

**How to set it up**:
- Set `LLM_PROVIDER` to `Gemini` or `OpenAI`.
- Fill only the *matching* API key (`GOOGLE_API_KEY` or `OPENAI_API_KEY`).
- Optionally customize models and integration settings.
- Save `.env`, then run `python run_pipeline_cli.py ...` or `python app.py`.

**What can be configured in `.env`**:
- **Provider and credentials**:
  - `LLM_PROVIDER`, `GOOGLE_API_KEY`, `OPENAI_API_KEY`
- **Model selection**:
  - `LLM_TEXT_MODEL`, `LLM_VISION_MODEL`
  - `GEMINI_TEXT_MODEL`, `GEMINI_VISION_MODEL`
  - `OPENAI_TEXT_MODEL`, `OPENAI_VISION_MODEL`
- **Ontology namespaces**:
  - `ILOG_BASE_URI`, `ILOG_INSTANCE_URI`, `ILOG_ATTR_URI`
- **GUI integrations**:
  - `GRAPHDB_URL`, `GRAPHDB_REPO`, `PROTEGE_PATH`

## Running The System
Execute the system in two phases:
- **Phase 1 (CLI only)** prepares the ontology baseline.
- **Phase 2 (CLI or Web GUI)** runs the KG pipeline through either CLI or the Flask web interface.

### Phase 1: Build the Core Ontology 
Run this phase when `ontology/ilog_core.ttl` is **missing**, **outdated**, or intentionally regenerated.

**Inputs for Phase 1**:
- Competency questions: `data/cqs.yaml`
- Seed ontology: `ontology/ilog_seed.ttl`

**Phase 1 outputs (module artifacts)**:
- Raw generated modules: `outputs/ontology_modules/raw_modules/ttl/`
- Validated modules + reports: `outputs/ontology_modules/validated_modules/`
- Flagged modules + reports: `outputs/ontology_modules/flagged_modules/`

**Step 1.** Generate ontology modules:
```bash
python -m ontology_generation.generate_modules
```

**Step 2.** Validate generated modules:
```bash
python -m ontology_generation.validate_all_modules
```

If any modules are **flagged**, correct the TTLs in `outputs/ontology_modules/flagged_modules/ttl/` and then run the merge step. Flagged modules that you corrected will be auto-promoted and merged.

**Step 3.** Merge validated & corrected modules into the core ontology:
```bash
python -m ontology_generation.merge_core_ontology
```

### Phase 2: Execute the KG Pipeline 
#### Option A: CLI Mode
Use `run_pipeline_cli.py` for scripted or batch-style execution:

**From inline text**:
```bash
python run_pipeline_cli.py --text "A robot moves a box to shelf A."
```

**From text file**:
```bash
python run_pipeline_cli.py --text-file data/example.txt
```

**From image**:
```bash
python run_pipeline_cli.py --image data/scene.jpg
```

**With metadata**:
```bash
python run_pipeline_cli.py --text "..." --scenario demo --tags robotics,warehouse
```

**Resume an existing run**:
```bash
python run_pipeline_cli.py --run-id 20260225_101530_ab12
```

#### Option B: Web GUI (Flask)
**Start the server**:
```bash
python app.py
```

**Open the application**:
```text
http://127.0.0.1:5000
```

**The GUI supports**:
- Run pipeline with text, text file, or image input.
- Select provider and model per run.
- Inspect run artifacts and debug files.
- Download TTL outputs.
- Open ontology files in [Protege](https://protege.stanford.edu) (if configured).
- Push KG files to [GraphDB](https://www.ontotext.com/products/graphdb/) (if configured).

#### Protege: View Ontology
Use this when you want to open the extended or core ontology in Protege from the GUI.

**Prerequisites (one-time setup)**:
- Download and install Protege.
- Set the local executable path in `.env`:
  - `PROTEGE_PATH` (absolute path to the Protege executable on your system)

**Open in Protege from the GUI**:
1. Ensure Protege is installed and `PROTEGE_PATH` is correct.
2. In the GUI, select `outputs/kg_runs/<run_id>/ilog_extended.ttl`.
3. Use the available actions:
   - **View in Protege** opens the selected `ilog_extended.ttl`.
   - **View Core in Protege** opens `ontology/ilog_core.ttl`.

#### GraphDB: Load Explicit and Implicit KG
Use this when you want to view `explicit_kg.ttl` or `kg_enriched_local_clean.ttl` inside GraphDB.

**Prerequisites (one-time setup)**:
- Download GraphDB and obtain a free license.
- Install GraphDB on your laptop and start the GraphDB server.
- Ensure `.env` has correct GraphDB settings:
  - `GRAPHDB_URL` (local GraphDB URL)
  - `GRAPHDB_REPO` (repository name)
- Create the repository in GraphDB **before** using the GUI import.

**Load a KG from the GUI**:
1. Start GraphDB (the server must already be running).
2. In the GUI, select either `explicit_kg.ttl` (explicit KG) or `kg_enriched_local_clean.ttl` (implicit/inferred KG).
3. Click **Load in GraphDB**. The selected KG will be loaded into the configured repository.

## Output Artifacts
Each run is stored under `outputs/kg_runs/<run_id>/`.

**Generated Artifacts:**

| File(s) | Description |
|---|---|
| `input.json` | Structured input package for the run (modality, source, metadata). |
| `input.txt` | Normalized text representation used by downstream extraction stages. |
| `meta.json` | Run-level metadata such as scenario and user-provided tags. |
| `triples_extracted.json` | Raw triples extracted from input text/image. |
| `triples_canonical.json` | Canonicalized triples after normalization. |
| `classified_triples.json` | Triples classified by type (for attribute materialization). |
| `triples_aligned.json` | Triples aligned to the core ontology. |
| `ilog_extended.ttl` | Extended ontology snapshot generated for the run. |
| `ontology_extension_decisions.json` | LLM decisions for extending the ontology. |
| `triples_aligned_extended.json` | Re-aligned triples after ontology extension. |
| `explicit_kg.ttl` | Explicit KG built from validated triples and materialized attributes. |
| `kg_enriched_local_clean.ttl` | Post-processed inferred KG with cleaned/filtered reasoning output. |
| `status.json` | Live stage/state/progress for the current run. |
| `runtime.json` | Per-stage runtime breakdown for performance tracking. |

## Troubleshooting
- `ModuleNotFoundError` for local packages:
  Use `pip install -e .` in the *active environment*.
- Missing API key errors:
  Ensure `LLM_PROVIDER` matches the configured key (`GOOGLE_API_KEY` or `OPENAI_API_KEY`).
- Core ontology missing:
  Generate/update `ontology/ilog_core.ttl` via Phase 1.
- GraphDB import issues:
  Verify `GRAPHDB_URL`, `GRAPHDB_REPO`, and [GraphDB](https://www.ontotext.com/products/graphdb/) repository availability.
- Protege actions unavailable:
  Set `PROTEGE_PATH` to the [Protege](https://protege.stanford.edu) executable or installation directory.


## Author
| Name | Contact |
|---|---|
| Saranya Vanga | st185587@stud.uni-stuttgart.de |

## License
Closed-source: for academic and research use under the University of Stuttgart.
