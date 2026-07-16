#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from _common import run_accoreconsole, script_path, trust_lisp_directory
from plot_master_pdf import choose_a1_media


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
    xmin, ymin, xmax, ymax = manifest["frame"]
    orientation = "L" if (xmax - xmin) >= (ymax - ymin) else "P"
    media = choose_a1_media(manifest.get("pdf_media", []))
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    prep = Path(__file__).with_name("prepare_plot.lsp")
    isolator = Path(__file__).with_name("plot_hard_hatches.lsp")
    source_layer = hard["source_layer"].replace('\\', '\\\\').replace('"', '\\"')
    frame_layer = manifest["frame_layer"].replace('\\', '\\\\').replace('"', '\\"')

    for name in ("light", "medium", "dark"):
        output = output_dir / f"hard_{name}.pdf"
        script = output.with_suffix(".plot.scr")
        styles = hard["materials"][name]["styles"]
        lines = [
            "FILEDIA", "0", "CMDDIA", "0", "BACKGROUNDPLOT", "0", "TILEMODE", "1",
            trust_lisp_directory(prep),
            f'(load "{script_path(prep)}")', f'(load "{script_path(isolator)}")', "(cpv2-prepare-plot)",
            f'(cpv2-isolate-hatch-styles "{source_layer}" "{frame_layer}" \'{lisp_list(styles)})',
            "_.-PLOT", "_Y", "Model", args.device, media, "M", orientation, "N", "W",
            f"{xmin},{ymin}", f"{xmax},{ymax}", "F", "C", "Y", args.plot_style,
            "N", "A", str(output), "Y", "Y", "(cpv2-restore-hatch-styles)", "_.QUIT", "_Y", "",
        ]
        script.write_text("\n".join(lines) + "\n", encoding="utf-8")
        run_accoreconsole(Path(manifest["dwg"]), script, args.accoreconsole, args.timeout)
        if not output.exists() or not output.stat().st_size:
            raise RuntimeError(f"AutoCAD did not create isolated material PDF: {output}")
    print(output_dir)


if __name__ == "__main__":
    main()
