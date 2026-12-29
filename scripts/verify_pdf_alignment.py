#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

if __package__:
    from ._common import load_pikepdf
else:
    from _common import load_pikepdf


def box_values(box) -> list[float]:
    return [round(float(value), 4) for value in box]


def main() -> None:
    parser = argparse.ArgumentParser(description="Reject semantic PDFs whose page geometry differs from the master A1 page.")
    parser.add_argument("--master", required=True)
    parser.add_argument("--semantic-manifest", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--paper-tolerance-mm", type=float, default=2.0)
    args = parser.parse_args()

    pikepdf = load_pikepdf()
    semantic = json.loads(Path(args.semantic_manifest).read_text(encoding="utf-8"))
    if not semantic or "master" in semantic:
        raise SystemExit("Expected semantic PDFs with distinct roles, excluding master")
    frame = next(iter(semantic.values())).get("registration_layer")
    for role, item in semantic.items():
        registration = item.get("registration_layer")
        if not registration:
            raise SystemExit(f"{role}: semantic PDF has no registration_layer metadata")
        if registration != frame:
            raise SystemExit(f"{role}: registration layer differs from the other semantic PDFs")
        if registration not in item.get("layers", []):
            raise SystemExit(f"{role}: registration layer {registration!r} is not visible in the semantic PDF")
    paths = {"master": str(Path(args.master).resolve())}
    paths.update({role: item["pdf"] for role, item in semantic.items()})
    records = {}
    baseline = None
    errors = []
    for role, path in paths.items():
        with pikepdf.Pdf.open(path) as pdf:
            if len(pdf.pages) != 1:
                errors.append(f"{role}: expected one page, got {len(pdf.pages)}")
                continue
            page = pdf.pages[0]
            media = box_values(page.MediaBox)
            crop = box_values(page.get("/CropBox", page.MediaBox))
            rotate = int(page.get("/Rotate", 0))
            signature = {"media_box": media, "crop_box": crop, "rotate": rotate}
            records[role] = signature
            if baseline is None:
                baseline = signature
            elif signature != baseline:
                errors.append(f"{role}: page geometry differs from master")
    if baseline:
        width_pt = baseline["media_box"][2] - baseline["media_box"][0]
        height_pt = baseline["media_box"][3] - baseline["media_box"][1]
        width_mm, height_mm = width_pt / 72 * 25.4, height_pt / 72 * 25.4
        expected = sorted([594.0, 841.0])
        actual = sorted([width_mm, height_mm])
        if any(abs(a - b) > args.paper_tolerance_mm for a, b in zip(actual, expected)):
            errors.append(f"Master page is not A1: {width_mm:.2f} x {height_mm:.2f} mm")
    report = {"ok": not errors, "records": records, "errors": errors}
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if errors:
        raise SystemExit("; ".join(errors))
    print(output)


if __name__ == "__main__":
    main()
