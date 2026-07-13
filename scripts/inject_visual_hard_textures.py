#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Expose one aligned hardscape texture PDF to each visually classified gray material group.")
    parser.add_argument("--semantic-manifest", required=True)
    args = parser.parse_args()
    path = Path(args.semantic_manifest).resolve()
    semantic = json.loads(path.read_text(encoding="utf-8"))
    texture = semantic.get("texture_hard")
    if not texture:
        raise RuntimeError("Semantic manifest has no texture_hard PDF")
    for name in ("light", "medium", "dark"):
        record = dict(texture)
        record["visual_material_split"] = True
        semantic[f"texture_hard_{name}"] = record
    path.write_text(json.dumps(semantic, ensure_ascii=False, indent=2), encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
