#!/usr/bin/env python3
from __future__ import annotations

import argparse
import uuid
from pathlib import Path

from _common import sha256_file, read_text_auto, run_accoreconsole, script_path, trust_lisp_directory, write_json


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect DWG layers, 0000-tukuang bounds, and PDF media names.")
    parser.add_argument("--dwg", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--frame-layer", default="0000-tukuang")
    parser.add_argument("--accoreconsole")
    parser.add_argument("--timeout", type=int, default=240)
    args = parser.parse_args()

    dwg = Path(args.dwg).resolve()
    output = Path(args.output).resolve()
    work = output.parent / ".cad-inspect"
    work.mkdir(parents=True, exist_ok=True)
    # Never bind an old TSV to a newly inspected drawing on a silent console failure.
    revision = sha256_file(dwg)
    tsv = work / f"manifest-{uuid.uuid4().hex}.tsv"
    lisp = Path(__file__).with_name("inspect_dwg.lsp")
    scr = work / "inspect.scr"
    scr.write_text(
        "\n".join([
            "FILEDIA", "0", "CMDDIA", "0",
            trust_lisp_directory(lisp),
            f'(load "{script_path(lisp)}")',
            f'(cpv2-inspect "{script_path(tsv)}" "{args.frame_layer}")',
            "_.QUIT", "_Y", "",
        ]),
        encoding="utf-8",
    )
    run_accoreconsole(dwg, scr, args.accoreconsole, args.timeout)
    if not tsv.exists():
        raise RuntimeError("AutoCAD did not create the inspection manifest")

    frame = None
    layers: list[str] = []
    layer_details: list[dict[str, object]] = []
    media: list[str] = []
    hatches: list[dict[str, object]] = []
    for raw in read_text_auto(tsv).splitlines():
        parts = raw.split("\t")
        if not parts:
            continue
        if parts[0] == "FRAME" and len(parts) >= 5:
            frame = [float(value) for value in parts[1:5]]
        elif parts[0] == "LAYER" and len(parts) >= 2:
            layers.append(parts[1])
            layer_details.append({
                "name": parts[1],
                "flags": int(parts[2]) if len(parts) >= 3 else 0,
                "plot": bool(int(parts[3])) if len(parts) >= 4 else True,
                "entity_count": int(parts[4]) if len(parts) >= 5 else None,
                "frame_entity_count": int(parts[5]) if len(parts) >= 6 else None,
            })
        elif parts[0] == "MEDIA" and len(parts) >= 2:
            media.append(parts[1])
        elif parts[0] == "HATCH" and len(parts) >= 5:
            hatches.append({
                "layer": parts[1],
                "pattern": parts[2],
                "solid": int(parts[3]),
                "style": int(parts[4]),
            })
    if not frame:
        raise RuntimeError(f"Layer {args.frame_layer!r} did not define a frame")
    if sha256_file(dwg) != revision:
        raise RuntimeError("DWG changed during inspection; inspect again")
    tsv.replace(work / "manifest.tsv")
    write_json(output, {
        "dwg": str(dwg),
        "dwg_sha256": revision,
        "frame_layer": args.frame_layer,
        "frame": frame,
        "layers": sorted(set(layers), key=str.casefold),
        "layer_details": sorted(layer_details, key=lambda item: str(item["name"]).casefold()),
        "hatches": hatches,
        "pdf_media": media,
    })
    print(output)


if __name__ == "__main__":
    main()
