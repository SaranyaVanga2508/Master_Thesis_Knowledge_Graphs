from __future__ import annotations

import argparse
from pathlib import Path

from kg_pipeline.main_pipeline import (
    run_pipeline_from_image,
    run_pipeline_from_run_id,
    run_pipeline_from_text,
    run_pipeline_from_text_file,
)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the KG pipeline with text, text file, image, or existing run ID.",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--text", help="Raw input text.")
    group.add_argument("--text-file", type=Path, help="Path to a .txt file.")
    group.add_argument("--image", type=Path, help="Path to an image file.")
    group.add_argument("--run-id", help="Existing run ID under outputs/kg_runs.")

    parser.add_argument("--scenario", help="Optional scenario name.")
    parser.add_argument("--tags", help="Comma-separated tags, e.g. warehouse,robotics.")
 
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    tags = [t.strip() for t in args.tags.split(",")] if args.tags else None

    if args.text is not None:
        run_pipeline_from_text(
            text=args.text,
            scenario=args.scenario,
            tags=tags,
        )
    elif args.text_file is not None:
        run_pipeline_from_text_file(
            text_file=args.text_file,
            scenario=args.scenario,
            tags=tags,
        )
    elif args.image is not None:
        run_pipeline_from_image(
            image_path=args.image,
            scenario=args.scenario,
            tags=tags,
        )
    else:
        run_pipeline_from_run_id(
            run_id=args.run_id,
        )


if __name__ == "__main__":
    main()
