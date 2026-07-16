#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from _common import run_accoreconsole, script_path, trust_lisp_directory


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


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
    dwg = Path(manifest["dwg"])
    expected_hash = args.expected_dwg_sha256 or manifest.get("dwg_sha256")
    if expected_hash and sha256_file(dwg) != expected_hash:
        raise RuntimeError("DWG changed after inspection; re-run the layer confirmation workflow before plotting")
    xmin, ymin, xmax, ymax = manifest["frame"]
    orientation = "L" if (xmax - xmin) >= (ymax - ymin) else "P"
    media = choose_a1_media(manifest.get("pdf_media", []))
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    prep_lisp = Path(__file__).with_name("prepare_plot.lsp")
    script = output.with_suffix(".plot.scr")
    lines = [
        "FILEDIA", "0", "CMDDIA", "0", "BACKGROUNDPLOT", "0", "TILEMODE", "1",
        trust_lisp_directory(prep_lisp),
        f'(load "{script_path(prep_lisp)}")', "(cpv2-prepare-plot)",
        "_.-PLOT", "_Y", "Model", args.device, media, "M", orientation, "N", "W",
        f"{xmin},{ymin}", f"{xmax},{ymax}", "F", "C", "Y", args.plot_style,
        "Y" if args.plot_lineweights else "N", "A", str(output), "Y", "Y", "_.QUIT", "_Y", "",
    ]
    script.write_text("\n".join(lines) + "\n", encoding="utf-8")
    run_accoreconsole(dwg, script, args.accoreconsole, args.timeout)
    if not output.exists() or output.stat().st_size == 0:
        raise RuntimeError(f"AutoCAD did not create the master PDF: {output}")
    print(json.dumps({"pdf": str(output), "media": media, "orientation": orientation}, ensure_ascii=False))


if __name__ == "__main__":
    main()
