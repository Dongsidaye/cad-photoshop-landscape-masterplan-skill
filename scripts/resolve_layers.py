#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def resolve_role(available: list[str], spec: dict, *, first_floor: bool = False) -> tuple[list[str], list[str]]:
    lookup = {name.casefold(): name for name in available}
    resolved: list[str] = []
    missing: list[str] = []
    aliases = spec.get("aliases", {})
    for requested in spec.get("exact", []):
        found = lookup.get(requested.casefold())
        if not found:
            for alias in aliases.get(requested, []):
                found = lookup.get(alias.casefold())
                if found:
                    break
        if found and found not in resolved:
            resolved.append(found)
        elif not found:
            missing.append(requested)
    for pattern in spec.get("patterns", []):
        regex = re.compile(pattern, re.I)
        for name in available:
            if regex.search(name) and name not in resolved:
                resolved.append(name)
    if first_floor:
        # Present only equivalents of resolved native names or their configured
        # aliases in the review sheet. Apply the same exclusions afterwards.
        wanted = {name.casefold() for name in spec.get("exact", [])}
        wanted.update(a.casefold() for name in spec.get("exact", []) for a in aliases.get(name, ()))
        for name in available:
            if "|" in name and name.rsplit("|", 1)[-1].casefold() in wanted and name not in resolved:
                resolved.append(name)
    for pattern in spec.get("exclude_patterns", []):
        regex = re.compile(pattern, re.I)
        resolved = [name for name in resolved if not regex.search(name)]
    return resolved, missing


def main() -> None:
    parser = argparse.ArgumentParser(description="Resolve semantic CAD roles against the actual DWG layer list.")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--allow-required-missing", action="store_true", help="Write unresolved required roles without failing, for the user layer-confirmation stage.")
    args = parser.parse_args()

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    available = manifest["layers"]
    roles = {}
    errors = []
    for role, spec in config["roles"].items():
        resolved, missing = resolve_role(available, spec, first_floor=role == "building_first_floor")
        roles[role] = resolved
        if spec.get("required") and missing:
            errors.append({"role": role, "missing": missing})
    result = {"roles": roles, "errors": errors, "available_layers": available}
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if errors and not args.allow_required_missing:
        raise SystemExit(f"Required CAD layers are missing: {errors}")
    print(output)


if __name__ == "__main__":
    main()
