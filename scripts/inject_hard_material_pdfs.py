#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Add physically isolated hard-material PDFs to the aligned semantic manifest.")
    parser.add_argument("--semantic-manifest", required=True)
    parser.add_argument("--hard-material-manifest", required=True)
    parser.add_argument("--pdf-dir", required=True)
    args = parser.parse_args()

    semantic_path = Path(args.semantic_manifest).resolve()
    semantic = json.loads(semantic_path.read_text(encoding="utf-8"))
    hard = json.loads(Path(args.hard_material_manifest).read_text(encoding="utf-8"))
    pdf_dir = Path(args.pdf_dir).resolve()
    registration_layer = next(
        (item.get("registration_layer") for item in semantic.values() if item.get("registration_layer")),
        None,
    )
    if not registration_layer:
        raise RuntimeError("Semantic manifest does not declare a registration layer")
    for name in ("light", "medium", "dark"):
        pdf = pdf_dir / f"hard_{name}.pdf"
        if not pdf.exists() or not pdf.stat().st_size:
            raise RuntimeError(f"Missing hard material PDF: {pdf}")
        record = {
            "pdf": str(pdf),
            "hatch_styles": hard["materials"][name]["styles"],
            "registration_layer": registration_layer,
            "layers": [registration_layer, hard["source_layer"]],
            "physical_hatch_isolation": True,
        }
        semantic[f"evidence_hard_{name}"] = record
        semantic[f"texture_hard_{name}"] = record
    semantic_path.write_text(json.dumps(semantic, ensure_ascii=False, indent=2), encoding="utf-8")
    print(semantic_path)


if __name__ == "__main__":
    main()
