#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

if __package__:
    from ._common import load_pikepdf
else:
    from _common import load_pikepdf


def set_visibility(pdf, keep: set[str], pikepdf) -> tuple[list[str], list[str]]:
    props = pdf.Root.get("/OCProperties")
    if not props or not props.get("/OCGs"):
        raise RuntimeError("Master PDF has no AutoCAD optional-content layer groups")
    on = pikepdf.Array()
    off = pikepdf.Array()
    found = []
    groups = props["/OCGs"]
    for group in groups:
        name = str(group.get("/Name", ""))
        if name in keep:
            on.append(group)
            found.append(name)
        else:
            off.append(group)
    missing = sorted(keep.difference(found))
    default = props.get("/D", pikepdf.Dictionary())
    default["/ON"] = on
    default["/OFF"] = off
    default["/Order"] = pikepdf.Array(groups)
    if "/AS" in default:
        del default["/AS"]
    props["/D"] = default
    return found, missing


def main() -> None:
    parser = argparse.ArgumentParser(description="Create aligned semantic PDFs by changing only OCG visibility in one master PDF.")
    parser.add_argument("--master", required=True)
    parser.add_argument("--resolved-layers", required=True)
    parser.add_argument("--manifest", required=True, help="DWG inspection manifest with per-layer frame entity counts.")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--frame-layer", default="0000-tukuang")
    args = parser.parse_args()

    pikepdf = load_pikepdf()
    master = Path(args.master).resolve()
    resolved = json.loads(Path(args.resolved_layers).read_text(encoding="utf-8"))["roles"]
    inspection = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    layer_details = {item["name"]: item for item in inspection.get("layer_details", [])}
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs = {}
    skipped = {}
    for role, layers in resolved.items():
        if not layers:
            continue
        keep = set(layers)
        keep.add(args.frame_layer)
        output = output_dir / f"{role}.pdf"
        with pikepdf.Pdf.open(master) as pdf:
            found, missing = set_visibility(pdf, keep, pikepdf)
            unsafe_missing = []
            safe_missing = []
            for name in missing:
                detail = layer_details.get(name)
                count = detail.get("frame_entity_count") if detail else None
                if name != args.frame_layer and type(count) is int and count == 0:
                    safe_missing.append(name)
                else:
                    unsafe_missing.append({"layer": name, "detail": detail})
            if unsafe_missing:
                raise RuntimeError(f"Printable layers with possible frame content are absent from the master PDF OCG list for {role}: {unsafe_missing}")
            if not set(found).difference({args.frame_layer}):
                skipped[role] = {"layers": layers, "reason": f"No requested layer has printable entities inside {args.frame_layer}", "omitted_layers": safe_missing}
                continue
            pdf.save(output)
        outputs[role] = {
            "pdf": str(output),
            "layers": found,
            "omitted_layers": safe_missing,
            "registration_layer": args.frame_layer,
        }
    manifest = output_dir / "semantic-pdfs.json"
    manifest.write_text(json.dumps(outputs, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "skipped-semantic-layers.json").write_text(json.dumps(skipped, ensure_ascii=False, indent=2), encoding="utf-8")
    print(manifest)


if __name__ == "__main__":
    main()
