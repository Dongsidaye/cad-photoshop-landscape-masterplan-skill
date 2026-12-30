#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path

from _common import bundled_lisp_commands, cad_script_argument, lisp_string, run_accoreconsole, sha256_file


def choose_a1_media(names: list[str]) -> str:
    matches = [name for name in names if re.search(r"(?:^|_)A1(?:_|$)", name, re.I)]
    preferred = [name for name in matches if "841" in name and "594" in name and "full" in name.lower()]
    if preferred:
        return preferred[0]
    sized = [name for name in matches if "841" in name and "594" in name]
    if sized:
        return sized[0]
    if matches:
        return matches[0]
    return "ISO_full_bleed_A1_(841.00_x_594.00_MM)"


@dataclass(frozen=True)
class HatchIsolation:
    layer: str
    frame: str
    styles: tuple[str, ...]

    @classmethod
    def from_manifest(cls, layer: str, frame: str, styles: list[str]) -> HatchIsolation:
        if not isinstance(styles, list):
            raise ValueError("Hatch styles must be a list")
        return cls(cad_script_argument(layer, "Hatch source layer"),
                   cad_script_argument(frame, "Hatch frame layer"),
                   tuple(cad_script_argument(style, "Hatch style") for style in styles))

    def command(self) -> str:
        layer = lisp_string(self.layer, "Hatch source layer")
        frame = lisp_string(self.frame, "Hatch frame layer")
        styles = " ".join(lisp_string(style, "Hatch style") for style in self.styles)
        return f"(cpv2-isolate-hatch-styles {layer} {frame} '({styles}))"


def plot_pdf(manifest, output, args, isolate: HatchIsolation | None = None):
    """Keep native page geometry and freshness checks identical across all plots."""
    dwg = Path(manifest["dwg"])
    expected = getattr(args, "expected_dwg_sha256", None) or manifest.get("dwg_sha256")
    if expected and sha256_file(dwg) != expected:
        raise RuntimeError("DWG changed after inspection; re-run the layer confirmation workflow before plotting")
    xmin, ymin, xmax, ymax = manifest["frame"]
    orientation = "L" if xmax - xmin >= ymax - ymin else "P"
    media = cad_script_argument(choose_a1_media(manifest.get("pdf_media", [])), "plot media")
    device = cad_script_argument(args.device, "plot device")
    plot_style = cad_script_argument(args.plot_style, "plot style")
    output_argument = cad_script_argument(str(output), "plot output")
    output.parent.mkdir(parents=True, exist_ok=True)
    helpers = ["prepare_plot.lsp"]
    if isolate is not None:
        helpers.append("plot_hard_hatches.lsp")
    script = output.with_suffix(".plot.scr")
    lines = [
        "FILEDIA", "0", "CMDDIA", "0", "BACKGROUNDPLOT", "0", "TILEMODE", "1",
        *bundled_lisp_commands(*helpers), "(cpv2-prepare-plot)", *([isolate.command()] if isolate is not None else []),
        "_.-PLOT", "_Y", "Model", device, media, "M", orientation, "N", "W",
        f"{xmin},{ymin}", f"{xmax},{ymax}", "F", "C", "Y", plot_style,
        "Y" if getattr(args,"plot_lineweights",False) else "N", "A", output_argument, "Y", "Y",
        *(["(cpv2-restore-hatch-styles)"] if isolate is not None else []), "_.QUIT", "_Y", "",
    ]
    script.write_text("\n".join(lines) + "\n", encoding="utf-8")
    previous = output.stat().st_mtime_ns if output.exists() else None
    run_accoreconsole(dwg, script, args.accoreconsole, args.timeout)
    if not output.is_file() or not output.stat().st_size or output.stat().st_mtime_ns == previous:
        raise RuntimeError(f"AutoCAD did not create a fresh PDF: {output}")
    return media, orientation


def main() -> None:
    parser = argparse.ArgumentParser(description="Plot one native layered AutoCAD PDF using 0000-tukuang as the fixed window.")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--device", default="DWG To PDF.pc3")
    parser.add_argument("--plot-style", default="monochrome.ctb")
    parser.add_argument("--plot-lineweights", action="store_true", help="Enable AutoCAD object/CTB lineweights. Disabled by default for thin Photoshop linework.")
    parser.add_argument("--expected-dwg-sha256", help="Reject plotting if the DWG revision changed after layer confirmation.")
    parser.add_argument("--accoreconsole")
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()

    manifest_path = Path(args.manifest).resolve()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    output = Path(args.output).resolve()
    media, orientation = plot_pdf(manifest, output, args)
    print(json.dumps({"pdf": str(output), "media": media, "orientation": orientation}, ensure_ascii=False))


if __name__ == "__main__":
    main()
