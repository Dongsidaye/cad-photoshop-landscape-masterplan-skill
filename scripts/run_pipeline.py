#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def run(*args: str) -> None:
    subprocess.run([sys.executable, *args], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare one aligned CAD-to-Photoshop Magic Wand job.")
    parser.add_argument("--dwg", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--config")
    parser.add_argument("--frame-layer", help="Explicit project registration-frame layer. Defaults to config frame_layer.")
    parser.add_argument("--accoreconsole")
    parser.add_argument("--execute-photoshop", action="store_true")
    parser.add_argument("--reference-psd")
    parser.add_argument("--hard-material-mode", choices=["hatch", "visual"], default="hatch", help="Use native Hatch-style isolation when available, or classify three paving materials from aligned texture imagery.")
    parser.add_argument("--layer-plan", help="An edited layer-plan.json for this DWG.")
    parser.add_argument("--confirm-layer-plan", action="store_true", help="Permit PDF/PSD generation only after layer-plan.json is set to status=confirmed.")
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[1]
    scripts = root / "scripts"
    assets = root / "assets"
    output = Path(args.output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    config = Path(args.config).resolve() if args.config else assets / "default-config.json"
    config_data = json.loads(config.read_text(encoding="utf-8"))
    frame_layer = args.frame_layer or config_data.get("frame_layer", "0000-tukuang")
    manifest = output / "dwg-manifest.json"
    resolved = output / "resolved-layers.json"
    layer_plan = Path(args.layer_plan).resolve() if args.layer_plan else output / "layer-plan.json"
    confirmed_resolved = output / "confirmed-resolved-layers.json"
    master = output / "cad-master-a1.pdf"
    semantic_dir = output / "semantic-pdfs"
    semantic_manifest = semantic_dir / "semantic-pdfs.json"
    hard_material_manifest = output / "hard-materials.json"
    hard_material_dir = output / "hard-material-pdfs"
    alignment = output / "pdf-alignment-report.json"
    job = output / "photoshop-job.json"
    raster_dir = output / "analysis-rasters"
    raster_manifest = raster_dir / "analysis-rasters.json"
    base_classification = output / "region-classification.json"
    classification = base_classification
    classification_preview = output / "region-classification-preview.png"

    inspect_args = [str(scripts / "inspect_dwg.py"), "--dwg", args.dwg, "--output", str(manifest), "--frame-layer", frame_layer]
    plot_args = [str(scripts / "plot_master_pdf.py"), "--manifest", str(manifest), "--output", str(master)]
    if args.accoreconsole:
        inspect_args += ["--accoreconsole", args.accoreconsole]
        plot_args += ["--accoreconsole", args.accoreconsole]
    run(*inspect_args)
    run(str(scripts / "resolve_layers.py"), "--manifest", str(manifest), "--config", str(config), "--output", str(resolved), "--allow-required-missing")
    if not args.confirm_layer_plan:
        run(str(scripts / "create_layer_plan.py"), "--manifest", str(manifest), "--resolved-layers", str(resolved), "--output", str(layer_plan))
        raise SystemExit(
            "Layer confirmation required. Review all_open_dwg_layers, base_lineart, and individual_exports in "
            f"{layer_plan}; set status to 'confirmed', then re-run with --layer-plan {layer_plan} --confirm-layer-plan."
        )
    if not layer_plan.exists():
        raise SystemExit(f"Layer confirmation required, but layer plan was not found: {layer_plan}")
    run(str(scripts / "confirm_layer_plan.py"), "--manifest", str(manifest), "--resolved-layers", str(resolved), "--layer-plan", str(layer_plan), "--output", str(confirmed_resolved))
    manifest_hash = json.loads(manifest.read_text(encoding="utf-8")).get("dwg_sha256")
    if manifest_hash:
        plot_args += ["--expected-dwg-sha256", manifest_hash]
    run(*plot_args)
    run(str(scripts / "filter_master_pdf.py"), "--master", str(master), "--resolved-layers", str(confirmed_resolved), "--manifest", str(manifest), "--output-dir", str(semantic_dir), "--frame-layer", frame_layer)
    if args.hard_material_mode == "hatch":
        hard_args = [str(scripts / "resolve_hard_materials.py"), "--manifest", str(manifest), "--config", str(config), "--output", str(hard_material_manifest)]
        material_plot_args = [str(scripts / "plot_hard_material_pdfs.py"), "--manifest", str(manifest), "--hard-material-manifest", str(hard_material_manifest), "--output-dir", str(hard_material_dir)]
        if args.accoreconsole:
            material_plot_args += ["--accoreconsole", args.accoreconsole]
        run(*hard_args)
        run(*material_plot_args)
        run(str(scripts / "inject_hard_material_pdfs.py"), "--semantic-manifest", str(semantic_manifest), "--hard-material-manifest", str(hard_material_manifest), "--pdf-dir", str(hard_material_dir))
    run(str(scripts / "verify_pdf_alignment.py"), "--master", str(master), "--semantic-manifest", str(semantic_manifest), "--output", str(alignment))
    run(str(scripts / "rasterize_semantic_pdfs.py"), "--semantic-manifest", str(semantic_manifest), "--output-dir", str(raster_dir), "--dpi", "150", "--output", str(raster_manifest))
    run(str(scripts / "classify_regions.py"), "--raster-manifest", str(raster_manifest), "--config", str(config), "--output", str(base_classification), "--preview", str(classification_preview), "--magic-wand-helper", str(output / "magic-wand-helper.pdf"))
    if args.hard_material_mode == "visual":
        classification = output / "region-classification-three-gray-visual.json"
        run(str(scripts / "split_hard_materials_visual.py"), "--classification", str(base_classification), "--raster-manifest", str(raster_manifest), "--config", str(config), "--output", str(classification), "--preview", str(output / "region-classification-three-gray-visual-preview.png"))
        run(str(scripts / "inject_visual_hard_textures.py"), "--semantic-manifest", str(semantic_manifest))
    prepare_args = [str(scripts / "prepare_photoshop_job.py"), "--semantic-manifest", str(semantic_manifest), "--config", str(config), "--classification", str(classification), "--output-dir", str(output), "--output", str(job)]
    if args.reference_psd:
        prepare_args += ["--reference-psd", args.reference_psd]
    run(*prepare_args)
    (output / "photoshop-classification-reports").mkdir(parents=True, exist_ok=True)
    run(str(scripts / "render_js.py"), "--template", str(assets / "photoshop_workspace_template.jsx"), "--job", str(job), "--output", str(output / "photoshop-open-workspace.jsx"))
    run(str(scripts / "render_js.py"), "--template", str(assets / "photoshop_resume_workspace_template.jsx"), "--job", str(job), "--output", str(output / "photoshop-resume-workspace.jsx"))
    for role in ("building_first_floor", "texture_hard", "texture_runway", "texture_green", "texture_water", "magic_wand_helper"):
        run(str(scripts / "render_js.py"), "--template", str(assets / "photoshop_import_workspace_asset_template.jsx"), "--job", str(job), "--workspace-role", role, "--output", str(output / f"photoshop-import-{role}.jsx"))
    run(str(scripts / "render_js.py"), "--template", str(assets / "finalize_photoshop_template.jsx"), "--job", str(job), "--output", str(output / "photoshop-finalize.jsx"))
    if args.reference_psd:
        run(str(scripts / "render_js.py"), "--template", str(assets / "apply_reference_styles_template.jsx"), "--job", str(job), "--output", str(output / "photoshop-apply-reference-styles.jsx"))
    for class_name in ("building", "hard_light", "hard_medium", "hard_dark", "hard", "runway", "lawn", "shrub", "water"):
        run(str(scripts / "render_js.py"), "--template", str(assets / "apply_classification_template.jsx"), "--job", str(job), "--classification", str(classification), "--class-name", class_name, "--output", str(output / f"photoshop-apply-{class_name}.jsx"))
    if args.execute_photoshop:
        run(str(scripts / "run_photoshop_pipeline.py"), "--job", str(job), "--output-dir", str(output))
    print(job)


if __name__ == "__main__":
    main()
