#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def load_template(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    assets = (Path(__file__).resolve().parent.parent / "assets").resolve()
    if path.resolve().parent == assets and path.name.endswith("_template.jsx"):
        def expand(match):
            return (assets/"shared-jsx"/(match[1]+".jsx")).read_text(encoding="utf-8")
        text = re.sub(r"(?m)^__SHARED_JSX_([a-z_]+)__$", expand, text)
    return text


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv=None, *, load=read_json) -> None:
    parser = argparse.ArgumentParser(description="Render a Photoshop JSX template for one job or fill request.")
    parser.add_argument("--template", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--job")
    parser.add_argument("--group")
    parser.add_argument("--name")
    parser.add_argument("--color")
    parser.add_argument("--helper")
    parser.add_argument("--points", help="Semicolon-separated Photoshop pixel points: x,y;x,y")
    parser.add_argument("--classification")
    parser.add_argument("--class-name", choices=["building", "hard", "hard_light", "hard_medium", "hard_dark", "runway", "green", "lawn", "shrub", "water"])
    parser.add_argument("--output-path")
    parser.add_argument("--thin-manifest")
    parser.add_argument("--overlay-manifest")
    parser.add_argument("--output-dir")
    parser.add_argument("--workspace-role", choices=["building_first_floor", "texture_hard", "texture_runway", "texture_green", "texture_water", "magic_wand_helper"])
    parser.add_argument("--save-workspace", action="store_true", help="Save the workspace after this import, including replacement imports.")
    args = parser.parse_args(argv)

    text = load_template(Path(args.template))
    if "__JOB_PATH__" in text:
        if not args.job:
            raise SystemExit("--job is required by this template")
        text = text.replace("__JOB_PATH__", json.dumps(str(Path(args.job).resolve()).replace("\\", "/"), ensure_ascii=False))
    if "__FILL_SPEC__" in text:
        if not all([args.group, args.name, args.color]):
            raise SystemExit("--group, --name, and --color are required by this template")
        spec = {"group": args.group, "name": args.name, "color": args.color}
        text = text.replace("__FILL_SPEC__", json.dumps(spec, ensure_ascii=False))
    if "__HELPER_NAME__" in text:
        if not args.helper:
            raise SystemExit("--helper is required by this template")
        text = text.replace("__HELPER_NAME__", json.dumps(args.helper, ensure_ascii=False))
    if "__MAGIC_SPEC__" in text:
        if not args.helper or not args.points:
            raise SystemExit("--helper and --points are required by this template")
        points = []
        for item in args.points.split(";"):
            x, y = item.split(",", 1)
            points.append([float(x), float(y)])
        spec = {"helper": args.helper, "points": points, "tolerance": 0}
        text = text.replace("__MAGIC_SPEC__", json.dumps(spec, ensure_ascii=False))
    if "__CLASS_SPEC__" in text:
        if not args.job or not args.classification or not args.class_name:
            raise SystemExit("--job, --classification, and --class-name are required by this template")
        job_data = load(args.job)
        classification = load(args.classification)
        class_data = classification["classes"][args.class_name]
        mapping = {
            "building": {"group": "建筑", "layer": "建筑填色", "texture": None, "opacity": 0},
            "hard": {"group": "硬质", "layer": "硬质填色", "texture": None, "opacity": 0},
            "hard_light": {"group": "硬质/浅灰铺装", "layer": "浅灰铺装填色", "texture": None, "opacity": 0},
            "hard_medium": {"group": "硬质/中灰铺装", "layer": "中灰铺装填色", "texture": None, "opacity": 0},
            "hard_dark": {"group": "硬质/深灰铺装", "layer": "深灰铺装填色", "texture": None, "opacity": 0},
            "runway": {"group": "塑胶", "layer": "跑道塑胶填色", "texture": None, "opacity": 0},
            "green": {"group": "绿化", "layer": "绿化基础填色", "texture": "CAD-等高线草灌纹理", "opacity": 38},
            "lawn": {"group": "绿化", "layer": "草坪填色", "texture": None, "opacity": 0},
            "shrub": {"group": "绿化", "layer": "灌木填色", "texture": None, "opacity": 0},
            "water": {"group": "水体", "layer": "水体填色", "texture": None, "opacity": 0},
        }
        item = mapping[args.class_name]
        spec = dict(class_data)
        spec.update({
            "className": args.class_name,
            "group": item["group"],
            "layerName": item["layer"],
            "textureLayer": item["texture"],
            "textureOpacity": item["opacity"],
            "fillUnderlayExpandPx": job_data.get("fill_underlay_expand_px", 1),
            "keepEmptyLayer": args.class_name == "shrub",
            "color": job_data["colors"][args.class_name],
            "reportPath": str((Path(job_data["class_reports_dir"]) / f"{args.class_name}.txt").resolve()).replace("\\", "/"),
        })
        text = text.replace("__CLASS_SPEC__", json.dumps(spec, ensure_ascii=False))
    if "__OUTPUT_PATH__" in text:
        if not args.output_path:
            raise SystemExit("--output-path is required by this template")
        text = text.replace("__OUTPUT_PATH__", json.dumps(str(Path(args.output_path).resolve()).replace("\\", "/"), ensure_ascii=False))
    if "__OUTPUT_DIR__" in text:
        if not args.output_dir:
            raise SystemExit("--output-dir is required by this template")
        text = text.replace("__OUTPUT_DIR__", json.dumps(str(Path(args.output_dir).resolve()).replace("\\", "/"), ensure_ascii=False))
    if "__THIN_SPEC__" in text:
        if not args.job or not args.thin_manifest:
            raise SystemExit("--job and --thin-manifest are required by this template")
        job_data = load(args.job)
        thin = load(args.thin_manifest)
        names = {
            "base_lineart": ("CAD-基础线稿（8图层+0000-tukuang）", False, 100),
            "texture_hard": ("CAD-铺装排版纹理", True, 13),
            "texture_lawn": ("CAD-草坪纹理", True, 12),
            "texture_shrub": ("CAD-灌木纹理", True, 16),
            "texture_water": ("CAD-水景铺装纹理", True, 12),
        }
        layers = []
        for role, (name, preserve_mask, opacity) in names.items():
            if role in thin:
                layers.append({"name": name, "pdf": thin[role]["pdf"].replace("\\", "/"), "preserveMask": preserve_mask, "opacity": opacity})
        output_dir = Path(job_data["final_psd"]).parent
        spec = {
            "documentName": job_data["document_name"],
            "dpi": job_data["dpi"],
            "layers": layers,
            "outputPsd": str((output_dir / "landscape_color_plan_magic_wand_final_thinline.psd").resolve()).replace("\\", "/"),
            "outputPreview": str((output_dir / "landscape_color_plan_magic_wand_preview_thinline.jpg").resolve()).replace("\\", "/"),
            "donePath": str((output_dir / "photoshop-thinline.done").resolve()).replace("\\", "/"),
        }
        text = text.replace("__THIN_SPEC__", json.dumps(spec, ensure_ascii=False))
    if "__OVERLAY_SPEC__" in text:
        if not args.job or not args.overlay_manifest:
            raise SystemExit("--job and --overlay-manifest are required by this template")
        job_data = load(args.job)
        semantic = load(args.overlay_manifest)
        output_dir = Path(job_data["final_psd"]).parent
        spec = {
            "documentName": job_data["document_name"],
            "dpi": job_data["dpi"],
            "buildingPdf": semantic.get("building_first_floor", {}).get("pdf"),
            "runwayPdf": semantic.get("texture_runway", {}).get("pdf"),
            "donePath": str((output_dir / "photoshop-building-runway-import.done").resolve()).replace("\\", "/"),
        }
        if spec["buildingPdf"]: spec["buildingPdf"] = spec["buildingPdf"].replace("\\", "/")
        if spec["runwayPdf"]: spec["runwayPdf"] = spec["runwayPdf"].replace("\\", "/")
        text = text.replace("__OVERLAY_SPEC__", json.dumps(spec, ensure_ascii=False))
    if "__WORKSPACE_IMPORT_SPEC__" in text:
        if not args.job or not args.workspace_role:
            raise SystemExit("--job and --workspace-role are required by this template")
        job_data = load(args.job)
        mapping = {
            "building_first_floor": (job_data["pdfs"].get("building_first_floor"), "CAD-建筑首层", "CAD线稿", True, True, False),
            "texture_hard": (job_data["pdfs"].get("texture_hard"), "CAD-铺装排版纹理", "硬质", False, True, False),
            "texture_runway": (job_data["pdfs"].get("texture_runway"), "CAD-跑道图案纹理", "塑胶", False, True, False),
            "texture_green": (job_data["pdfs"].get("texture_green"), "CAD-等高线草灌纹理", "绿化", False, True, False),
            "texture_water": (job_data["pdfs"].get("texture_water"), "CAD-水景铺装纹理", "水体", False, True, False),
            "magic_wand_helper": (job_data.get("magic_wand_helper"), "魔棒辅助-统一闭合边界", "选区辅助", False, False, True),
        }
        path, name, group, visible, antialias, save_workspace = mapping[args.workspace_role]
        spec = {
            "role": args.workspace_role,
            "path": path,
            "name": name,
            "group": group,
            "visible": visible,
            "antiAlias": antialias,
            "saveWorkspace": save_workspace or args.save_workspace,
            "marker": str((Path(job_data["workspace_psd"]).parent / f"photoshop-import-{args.workspace_role}.done").resolve()).replace("\\", "/"),
        }
        text = text.replace("__WORKSPACE_IMPORT_SPEC__", json.dumps(spec, ensure_ascii=False))
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
