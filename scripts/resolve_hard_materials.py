#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path


def style_key(hatch: dict[str, object]) -> str:
    return f"{hatch['pattern']}|solid={hatch['solid']}|style={hatch['style']}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Resolve the three paving Hatch styles into light, medium, and dark material evidence.")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    materials = config["hard_materials"]
    source_layer = materials["source_layer"]
    hatches = [item for item in manifest.get("hatches", []) if item["layer"].casefold() == source_layer.casefold()]
    if not hatches:
        raise RuntimeError(f"No HATCH entities were found on {source_layer!r}; cannot split paving into three materials")

    observed = Counter(style_key(item) for item in hatches)
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    missing_configuration = [name for name in ("light", "medium", "dark") if not materials[name].get("patterns", [])]
    if missing_configuration:
        candidate = {
            "source_layer": source_layer,
            "observed": [{"style": key, "count": count} for key, count in sorted(observed.items())],
            "needs_pattern_mapping": missing_configuration,
        }
        output.write_text(json.dumps(candidate, ensure_ascii=False, indent=2), encoding="utf-8")
        raise RuntimeError(f"Wrote Hatch candidates to {output}; map styles for: {', '.join(missing_configuration)}")

    assignments: dict[str, list[str]] = {}
    used: set[str] = set()
    for name in ("light", "medium", "dark"):
        patterns = list(materials[name].get("patterns", []))
        if not patterns:
            available = ", ".join(f"{key} ({count})" for key, count in sorted(observed.items()))
            raise RuntimeError(
                f"hard_materials.{name}.patterns is empty. Inspect the reported Hatch styles and map it explicitly. Available: {available}"
            )
        matches = [key for key in observed if key in patterns or key.split("|", 1)[0] in patterns]
        if not matches:
            raise RuntimeError(f"No observed Hatch style matched hard_materials.{name}.patterns: {patterns}")
        duplicate = used.intersection(matches)
        if duplicate:
            raise RuntimeError(f"Hatch styles are assigned to more than one material: {sorted(duplicate)}")
        assignments[name] = matches
        used.update(matches)

    if materials.get("require_exactly_three_hatch_styles", False) and len(observed) != 3:
        found = ", ".join(f"{key} ({count})" for key, count in sorted(observed.items()))
        raise RuntimeError(f"Expected exactly three paving Hatch styles on {source_layer!r}; found {len(observed)}: {found}")
    unassigned = sorted(set(observed).difference(used))
    if unassigned:
        raise RuntimeError(f"Unassigned paving Hatch styles: {unassigned}")

    result = {
        "source_layer": source_layer,
        "observed": [{"style": key, "count": count} for key, count in sorted(observed.items())],
        "materials": {
            name: {
                "styles": assignments[name],
                "reference_style": materials[name]["reference_style"],
                "color": materials[name]["color"],
            }
            for name in ("light", "medium", "dark")
        },
    }
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
