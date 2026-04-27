from __future__ import annotations

import argparse
from pathlib import Path

from ..io.input_acquisition import create_from_text, create_from_image


def main() -> None:
    parser = argparse.ArgumentParser(prog="kg-pipeline")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # Text subcommand.
    p_text = sub.add_parser("text", help="Create a KG run from text input")
    p_text.add_argument("--text", type=str, help="Inline scene description text")
    p_text.add_argument("--file", type=str, help="Path to a .txt file containing the scene description")
    p_text.add_argument("--scenario", type=str, default=None)
    p_text.add_argument("--tags", type=str, default="")
    p_text.add_argument("--out", type=str, default=str(Path("outputs") / "kg_runs"))

    # Image subcommand.
    p_image = sub.add_parser("image", help="Create a KG run from image input")
    p_image.add_argument("--file", type=str, required=True, help="Path to an image file")
    p_image.add_argument("--scenario", type=str, default=None)
    p_image.add_argument("--tags", type=str, default="")
    p_image.add_argument("--out", type=str, default=str(Path("outputs") / "kg_runs"))

    args = parser.parse_args()

    if args.cmd == "text":
        if bool(args.text) == bool(args.file):
            raise SystemExit("Provide exactly one of --text or --file.")

        if args.file:
            text = Path(args.file).read_text(encoding="utf-8")
            source = "cli_file"
        else:
            text = args.text
            source = "cli_text"

        tags = [t.strip() for t in args.tags.split(",") if t.strip()]
        runs_dir = Path(args.out)

        pkg = create_from_text(text=text, scenario=args.scenario, tags=tags, runs_dir=runs_dir)
        # Overwrite the source if it came from a file.
        pkg.source = source

        print("Run created")
        print(f"  run_id: {pkg.run_id}")
        print(f"  path  : {runs_dir / pkg.run_id}")

    elif args.cmd == "image":
        image_path = Path(args.file)
        tags = [t.strip() for t in args.tags.split(",") if t.strip()]
        runs_dir = Path(args.out)

        pkg = create_from_image(
            image_path=image_path,
            scenario=args.scenario,
            tags=tags,
            runs_dir=runs_dir,
        )

        print("Run created")
        print(f"  run_id: {pkg.run_id}")
        print(f"  path  : {runs_dir / pkg.run_id}")


if __name__ == "__main__":
    main()
