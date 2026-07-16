#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


PIPELINE_REQUIRED_EXPORTS = {"select_all", "select_building", "select_hard", "select_green"}


def fail(message: str) -> None:
    raise SystemExit(f"Layer plan is not valid: {message}")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def unique_existing(layers: object, available: set[str], field: str) -> list[str]:
    if not isinstance(layers, list) or not all(isinstance(item, str) for item in layers):
        fail(f"{field}.layers must be a list of layer names")
    unknown = sorted(set(layers).difference(available))
    if unknown:
        fail(f"{field} contains layers not in this DWG: {unknown}")
    return list(dict.fromkeys(layers))


def include_xref_equivalents(layers: list[str], supported: list[str]) -> tuple[list[str], list[str]]:
    """Include resolved XREF layers whose post-pipe name matches a selected layer."""
    suffixes = {name.rsplit("|", 1)[-1].casefold() for name in layers}
    expanded = list(layers)
    added = []
    for candidate in supported:
        if candidate in expanded:
            continue
        if candidate.rsplit("|", 1)[-1].casefold() in suffixes:
            expanded.append(candidate)
            added.append(candidate)
    return expanded, added


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate a confirmed CAD layer export plan and produce resolved roles.")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--resolved-layers", required=True, help="Fresh role resolution used to restrict the plan to supported exports.")
    parser.add_argument("--layer-plan", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    resolution = json.loads(Path(args.resolved_layers).read_text(encoding="utf-8"))
    plan = json.loads(Path(args.layer_plan).read_text(encoding="utf-8"))
    if plan.get("status") != "confirmed":
        fail("set status to exactly 'confirmed' after the user has approved the plan")
    if plan.get("dwg") != manifest.get("dwg"):
        fail("plan DWG does not match the inspected DWG")
    dwg = Path(manifest["dwg"])
    if not dwg.exists():
        fail(f"inspected DWG no longer exists: {dwg}")
    expected_hash = manifest.get("dwg_sha256")
    if expected_hash and sha256_file(dwg) != expected_hash:
        fail("DWG changed after inspection; save it, re-run layer inspection, and obtain a new user confirmation")
    if plan.get("dwg_sha256") != expected_hash:
        fail("plan was created from a different DWG revision")
    frame = manifest["frame_layer"]
    if plan.get("frame_layer") != frame:
        fail(f"frame_layer must remain {frame!r}")

    available = set(manifest["layers"])
    roles = {
        "base_lineart": unique_existing(plan.get("base_lineart", {}).get("layers"), available, "base_lineart")
    }
    if not roles["base_lineart"]:
        fail("base_lineart cannot be empty")
    exports = plan.get("individual_exports")
    if not isinstance(exports, list):
        fail("individual_exports must be a list")
    seen_roles: set[str] = set()
    allowed_roles = set(resolution.get("roles", {})).difference({"base_lineart"})
    decisions = []
    for item in exports:
        if not isinstance(item, dict) or not isinstance(item.get("role"), str):
            fail("each individual export needs a role")
        role = item["role"]
        if role not in allowed_roles:
            fail(f"unsupported export role {role!r}; add it to the skill configuration before using it")
        if role in seen_roles or role == "base_lineart":
            fail(f"duplicate or reserved export role: {role}")
        seen_roles.add(role)
        enabled = item.get("enabled") is True
        layers = unique_existing(item.get("layers", []), available, f"individual_exports[{role}]")
        auto_xref_layers = []
        include_xrefs = item.get("include_xref_equivalents", role == "building_first_floor") is True
        if enabled and include_xrefs:
            supported = resolution.get("roles", {}).get(role, [])
            layers, auto_xref_layers = include_xref_equivalents(layers, supported)
        if role in PIPELINE_REQUIRED_EXPORTS and not enabled:
            fail(f"required Photoshop export {role!r} cannot be disabled")
        if enabled and not layers:
            fail(f"enabled export {role!r} cannot have an empty layer list")
        if enabled:
            roles[role] = layers
        decisions.append({
            "role": role,
            "enabled": enabled,
            "layers": layers,
            "include_xref_equivalents": include_xrefs,
            "auto_included_xref_equivalents": auto_xref_layers,
        })
    missing_required = sorted(PIPELINE_REQUIRED_EXPORTS.difference(seen_roles))
    if missing_required:
        fail(f"layer plan is missing required Photoshop exports: {missing_required}")

    result = {
        "roles": roles,
        "errors": [],
        "available_layers": manifest["layers"],
        "frame_layer": frame,
        "dwg_sha256": expected_hash,
        "confirmed_layer_plan": str(Path(args.layer_plan).resolve()),
        "decisions": decisions,
    }
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
