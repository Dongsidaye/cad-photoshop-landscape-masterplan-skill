#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from plot_master_pdf import plot_pdf


def lisp_list(values: list[str]) -> str:
    escaped = [value.replace('\\', '\\\\').replace('"', '\\"') for value in values]
    return "(" + " ".join(f'"{value}"' for value in escaped) + ")"


def main() -> None:
    parser = argparse.ArgumentParser(description="Plot one native, frame-aligned PDF for each paving Hatch style bucket.")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--hard-material-manifest", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--device", default="DWG To PDF.pc3")
    parser.add_argument("--plot-style", default="monochrome.ctb")
    parser.add_argument("--accoreconsole")
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    hard = json.loads(Path(args.hard_material_manifest).read_text(encoding="utf-8"))
    output_dir = Path(args.output_dir).resolve()
    source_layer = hard["source_layer"].replace('\\', '\\\\').replace('"', '\\"')
    frame_layer = manifest["frame_layer"].replace('\\', '\\\\').replace('"', '\\"')

    for name in ("light", "medium", "dark"):
        output = output_dir / f"hard_{name}.pdf"
        styles = hard["materials"][name]["styles"]
        isolate = f'(cpv2-isolate-hatch-styles "{source_layer}" "{frame_layer}" \'{lisp_list(styles)})'
        plot_pdf(manifest, output, args, isolate)
    print(output_dir)


if __name__ == "__main__":
    main()
