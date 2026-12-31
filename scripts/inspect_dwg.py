#!/usr/bin/env python3
from __future__ import annotations

import argparse
import uuid
from pathlib import Path

from _common import bundled_lisp_commands, checked_frame, lisp_string, read_text_auto, run_accoreconsole, sha256_file, write_json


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
    if output == dwg or (output.exists() and output.samefile(dwg)):
        raise ValueError("Inspection output must be separate from the source drawing")
    work = output.parent / ".cad-inspect"
    work.mkdir(parents=True, exist_ok=True)
    # Never bind an old TSV to a newly inspected drawing on a silent console failure.
    revision = sha256_file(dwg)
    token = uuid.uuid4().hex
    tsv = work / f"manifest-{token}.tsv"
    scr = work / f"inspect-{token}.scr"
    tsv_argument = lisp_string(tsv.as_posix(), "inspection output path")
    frame_argument = lisp_string(args.frame_layer, "frame layer")
    scr.write_text(
        "\n".join([
            "FILEDIA", "0", "CMDDIA", "0",
            "TILEMODE", "1", "_.UCS", "_World", "_.PLAN", "_World",
            *bundled_lisp_commands("inspect_dwg.lsp"),
            f"(cpv2-inspect {tsv_argument} {frame_argument})",
            "_.QUIT", "_Y", "",
        ]),
        encoding="utf-8-sig",
    )
    run_accoreconsole(dwg, scr, args.accoreconsole, args.timeout)
    if not tsv.exists():
        raise RuntimeError("AutoCAD did not create the inspection manifest")

    frame = None
    layers: list[str] = []
    layer_details: list[dict[str, object]] = []
    media: list[str] = []
    hatches: list[dict[str, object]] = []
    lines = read_text_auto(tsv).splitlines()
    for raw in lines:
        parts = raw.split("\t")
        if not parts:
            continue
        if parts[0] == "FRAME" and len(parts) == 5 and frame is None:
            frame = checked_frame([float(value) for value in parts[1:]])
        elif parts[0] == "LAYER" and len(parts) == 6 and parts[1]:
            layers.append(parts[1])
            layer_details.append({
                "name": parts[1],
                "flags": int(parts[2]),
                "plot": bool(int(parts[3])),
                "entity_count": int(parts[4]),
                "frame_entity_count": int(parts[5]),
            })
        elif parts[0] == "MEDIA" and len(parts) >= 2:
            media.append(parts[1])
        elif parts[0] == "HATCH" and len(parts) == 5:
            hatches.append({
                "layer": parts[1],
                "pattern": parts[2],
                "solid": int(parts[3]),
                "style": int(parts[4]),
            })
        elif parts[0] != "END":
            raise RuntimeError("Malformed inspection record")
    if not frame:
        raise RuntimeError(f"Layer {args.frame_layer!r} did not define a frame")
    trailer = f"END\t{len(layers)}\t{len(hatches)}"
    if (not layers or lines[-1] != trailer or len(lines) != 2+len(layers)+len(hatches)+len(media)
            or len(set(layers)) != len(layers)):
        raise RuntimeError("Incomplete inspection manifest")
    draft = output.parent / f".inspect-{token}.tmp"
    result = {
        "dwg": str(dwg),
        "dwg_sha256": revision,
        "frame_layer": args.frame_layer,
        "frame": frame,
        "layers": sorted(set(layers), key=str.casefold),
        "layer_details": sorted(layer_details, key=lambda item: str(item["name"]).casefold()),
        "hatches": hatches,
        "pdf_media": media,
    }
    try:
        write_json(draft, result)
        if sha256_file(dwg) != revision:
            raise RuntimeError("DWG changed during inspection; inspect again")
        tsv.replace(work / "manifest.tsv")
        draft.replace(output)
    finally:
        draft.unlink(missing_ok=True)
    print(output)


if __name__ == "__main__":
    main()
