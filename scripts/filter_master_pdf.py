#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load_pikepdf():
    deps = Path(__file__).resolve().parents[2] / "python_deps"
    if deps.exists():
        sys.path.insert(0, str(deps))
    import pikepdf
    return pikepdf


def set_visibility(pdf, keep: set[str], pikepdf) -> list[str]:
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
    if missing:
        raise RuntimeError(f"Layers are absent from the master PDF OCG list: {missing}")
    default = props.get("/D", pikepdf.Dictionary())
    default["/ON"] = on
    default["/OFF"] = off
    default["/Order"] = pikepdf.Array(groups)
    if "/AS" in default:
        del default["/AS"]
    props["/D"] = default
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description="Create aligned semantic PDFs by changing only OCG visibility in one master PDF.")
    parser.add_argument("--master", required=True)
    parser.add_argument("--resolved-layers", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--frame-layer", default="0000-tukuang")
    args = parser.parse_args()

    pikepdf = load_pikepdf()
    master = Path(args.master).resolve()
    resolved = json.loads(Path(args.resolved_layers).read_text(encoding="utf-8"))["roles"]
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs = {}
    for role, layers in resolved.items():
        if not layers:
            continue
        keep = set(layers)
        keep.add(args.frame_layer)
        output = output_dir / f"{role}.pdf"
        with pikepdf.Pdf.open(master) as pdf:
            found = set_visibility(pdf, keep, pikepdf)
            pdf.save(output)
        outputs[role] = {
            "pdf": str(output),
            "layers": found,
            "registration_layer": args.frame_layer,
        }
    manifest = output_dir / "semantic-pdfs.json"
    manifest.write_text(json.dumps(outputs, ensure_ascii=False, indent=2), encoding="utf-8")
    print(manifest)


if __name__ == "__main__":
    main()
