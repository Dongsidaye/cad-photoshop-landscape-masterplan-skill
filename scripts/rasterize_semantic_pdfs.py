#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load_fitz():
    deps = Path(__file__).resolve().parents[2] / "python_deps"
    if deps.exists():
        sys.path.insert(0, str(deps))
    import fitz
    return fitz


def main() -> None:
    parser = argparse.ArgumentParser(description="Rasterize aligned semantic PDFs for region analysis.")
    parser.add_argument("--semantic-manifest", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--dpi", type=int, default=150)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    fitz = load_fitz()
    semantic = json.loads(Path(args.semantic_manifest).read_text(encoding="utf-8"))
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    rendered = {}
    size = None
    for role, item in semantic.items():
        pdf_path = Path(item["pdf"]).resolve()
        with fitz.open(pdf_path) as doc:
            page = doc[0]
            pix = page.get_pixmap(dpi=args.dpi, colorspace=fitz.csGRAY, alpha=False)
            current = (pix.width, pix.height)
            if size is None:
                size = current
            elif current != size:
                raise RuntimeError(f"Raster canvas mismatch for {role}: {current} != {size}")
            png = output_dir / f"{role}.png"
            pix.save(png)
        rendered[role] = {"png": str(png), "pdf": str(pdf_path), "size": list(current)}
    result = {"dpi": args.dpi, "size": list(size or (0, 0)), "roles": rendered}
    output = Path(args.output).resolve()
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
