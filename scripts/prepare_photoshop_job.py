#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a Photoshop workspace job from aligned semantic PDFs.")
    parser.add_argument("--semantic-manifest", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--classification")
    parser.add_argument("--reference-psd")
    args = parser.parse_args()

    semantic = json.loads(Path(args.semantic_manifest).read_text(encoding="utf-8"))
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    required = ["base_lineart", "select_all", "select_building", "select_hard", "select_green"]
    missing = [role for role in required if role not in semantic]
    if missing:
        raise SystemExit(f"Semantic PDFs are missing required roles: {missing}")
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    classification_data = json.loads(Path(args.classification).read_text(encoding="utf-8")) if args.classification else {}
    job = {
        "dpi": 600,
        "document_name": "Landscape_Color_Plan_MagicWand",
        "groups": config["photoshop"]["groups"],
        "colors": config["photoshop"]["colors"],
        "fill_underlay_expand_px": config["photoshop"].get("fill_underlay_expand_px", 1),
        "magic_wand_minimum_px": max(
            4,
            int((config["classification"].get("boundary_close_radius", 2) + 1) * 4),
        ),
        "pdfs": {role: item["pdf"] for role, item in semantic.items()},
        "registration_layer": semantic["base_lineart"]["registration_layer"],
        "workspace_psd": str(output_dir / "landscape_color_plan_magic_wand_workspace.psd"),
        "workspace_open_done": str(output_dir / "photoshop-workspace-open.done"),
        "final_psd": str(output_dir / "landscape_color_plan_magic_wand_final.psd"),
        "preview_jpg": str(output_dir / "landscape_color_plan_magic_wand_preview.jpg"),
        "registration_report": str(output_dir / "photoshop-registration-report.txt"),
        "registration_preview": str(output_dir / "photoshop-registration-overlay.jpg"),
        "classification": str(Path(args.classification).resolve()) if args.classification else None,
        "magic_wand_helper": classification_data.get("magic_wand_helper"),
        "reference_psd": str(Path(args.reference_psd).resolve()) if args.reference_psd else None,
        "reference_styles": {
            "草坪填色": "绿化/草 拷贝",
            "灌木填色": "绿化/gm1",
            "浅灰铺装填色": config["hard_materials"]["light"]["reference_style"],
            "中灰铺装填色": config["hard_materials"]["medium"]["reference_style"],
            "深灰铺装填色": config["hard_materials"]["dark"]["reference_style"],
            "跑道塑胶填色": "塑胶/橙黄",
            "水体填色": "硬质/泳池马赛克"
        },
        "classification_preview": str(output_dir / "region-classification-preview.png"),
        "class_reports_dir": str(output_dir / "photoshop-classification-reports"),
        "style_report": str(output_dir / "photoshop-reference-style-report.txt"),
        "style_done": str(output_dir / "photoshop-reference-style.done"),
    }
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
