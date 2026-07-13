---
name: cad-landscape-color-plan-v2
description: Build an aligned, layered Photoshop landscape color plan from an AutoCAD DWG using a native A1 PDF plotted from 0000-tukuang, CAD semantic evidence, real Photoshop Magic Wand selections, separate lawn/shrub masks, and reusable layer styles copied from a reference PSD. Use for CAD景观彩平、DWG转PSD、景观总平填色、铺装/草坪/灌木/建筑/水体分区、参考PSD材质迁移、A1 600dpi Photoshop workflows, or when PDF line precision and CAD/PSD layer correspondence are required.
---

# CAD Landscape Color Plan V2

Build every deliverable from one native AutoCAD master PDF. Use Photoshop Magic Wand selections for all filled regions. Never reuse a reference image, external colored mask, or reference-project geometry as a final fill layer.

## Non-negotiable invariants

- Use `0000-tukuang` as the single plot window and include it in every semantic PDF.
- Plot one native A1 PDF with AutoCAD's PDF plotter and layer information enabled.
- Disable AutoCAD `PlotWithLineweights` for Photoshop-visible linework. Use CTB colors, but do not bake object/CTB line thickness into the PDF unless weighted construction lines are explicitly requested.
- Derive semantic PDFs from that master PDF without changing `MediaBox`, `CropBox`, rotation, or scale.
- Import every PDF in Photoshop at 600 dpi using `MediaBox`; never crop, fit, resize, translate, or clipboard-paste sparse layers.
- Create fills only from Photoshop's native contiguous Magic Wand selections.
- Preserve target CAD masks when transferring reference materials; copy only Layer Effects.
- Stop if PDF alignment or Photoshop registration verification fails.

## Mandatory layer confirmation

Before any PDF, PNG, or PSD is produced, inspect the DWG and create a user-reviewable layer plan:

```powershell
python scripts/run_pipeline.py `
  --dwg "C:\path\project.dwg" `
  --output-dir "C:\path\output"
```

This command stops after writing `layer-plan.json`. Show the user its `all_open_dwg_layers`, `base_lineart`, and `individual_exports` lists. Ask the user which layers to keep, remove, add to the complete linework, or export separately. Apply the user's changes, set `status` to `confirmed`, then continue. Never assume the default project configuration has been approved. The plan marks `select_all`, `select_building`, `select_hard`, and `select_green` as `required_for_pipeline`; they must be enabled and nonempty because Magic Wand cannot run safely without them. If the configured default layer is absent, keep going to this review stage and expose the missing default under `unresolved_required_roles`; do not silently replace it.

Inspect the saved DWG selected by `--dwg`. Require the user to save an actively edited AutoCAD drawing before inspection so its active layer table and geometry are present in the file being reviewed. The inspector records a SHA-256 revision fingerprint, validates it at confirmation, and validates it again immediately before plotting; if the DWG changes after review, discard the plan and scan again.

The frame layer `0000-tukuang` is fixed and automatically included in every PDF; it cannot be removed from the plan.

## Run after confirmation

```powershell
python scripts/run_pipeline.py `
  --dwg "C:\path\project.dwg" `
  --output-dir "C:\path\output" `
  --layer-plan "C:\path\output\layer-plan.json" `
  --confirm-layer-plan `
  --reference-psd "C:\path\reference-style.psd" `
  --hard-material-mode visual `
  --execute-photoshop
```

The runner:

1. Inspects DWG layers and `0000-tukuang` bounds.
2. Resolves exact, aliased, included, and excluded semantic roles from `assets/default-config.json`.
3. Plots one native AutoCAD A1 master PDF.
4. Creates aligned semantic PDFs by changing only optional-content visibility.
5. Verifies identical page geometry and registration-layer visibility.
6. Rasterizes semantic PDFs at 150 dpi for analysis only.
7. Inspects `1-铺装排版` Hatch `PatternName`/style records, prints three physically isolated but frame-aligned paving PDFs, then classifies building, light-gray paving, medium-gray paving, dark-gray paving, runway plastic, lawn, shrub, and water evidence.
8. Imports the same PDFs at A1/600dpi in a clean Photoshop document.
9. Executes native Magic Wand passes and rejects selections whose actual bounds disagree with the prediction.
10. Applies reference-PSD Layer Effects without copying its pixels, masks, or coordinates.
11. Saves the layered PSD, preview, registration report, class reports, and style-transfer report.

Use `--hard-material-mode hatch` when AutoCAD Hatch metadata is available. Use `--hard-material-mode visual` when the DWG cannot expose Hatch records: it evaluates the aligned `texture_hard` raster inside each hardscape Magic Wand region, clusters the visual paving density into light/medium/dark, records the cluster centers, and still uses the same PDF frame and Photoshop selections.

## CAD semantics

Keep the visible base line drawing limited to `0`, `1-跑道图案`, `1-铺装边界`, `1-铺装分隔`, `1-排水线`, `0-建筑轮廓线`, `1-构筑物（墙体）`, and `1-草坪边界`, plus `0000-tukuang` for registration.

Use additional layers only in hidden evidence/helper PDFs:

- Building: building outline and information layers. Export `0-建筑首层` as `CAD-建筑首层`; use `0-建筑信息`/`建筑信息新` only as declared compatibility aliases.
- Hardscape: paving layout, runway/plastic patterns, landscape-road hatches; exclude water names.
- Runway plastic: `1-跑道图案` and `1-塑胶图案`, placed in an independent `塑胶` group.
- Lawn: `1-草坪边界`, `1-草坪填充`, `005-草坪`, `005-绿化范围`, `009-terrain`.
- Shrub: `005-模纹绿篱`, `005-模纹绿篱填充`, `002-花境`, grass/shrub and groundcover lines.
- Water: pool boundary, underwater paving, water structures, water layers, fountains.

Add shrub and flower-border boundaries to the hidden unified closure helper, not to the visible base line drawing. Keep project-specific names in configuration, not JSX.

## Photoshop structure

Create these groups:

- `建筑`
- `硬质`
- `硬质/浅灰铺装`
- `硬质/中灰铺装`
- `硬质/深灰铺装`
- `绿化`, containing independent `草坪填色` and `灌木填色`
- `塑胶`, containing `跑道塑胶填色`
- `水体`
- `CAD线稿`
- `选区辅助`
- hidden `参考材质库-模型0707`

The automatic classification file records each 600dpi seed, predicted bounds, area, and evidence density. For every seed, show only `魔棒辅助-统一闭合边界`, invoke Photoshop Magic Wand with Contiguous and Anti-alias on, tolerance 0, and Sample All Layers off, then compare actual and predicted bounds. Record rejected regions rather than forcing a fill.

## Transfer reference materials

`photoshop-apply-reference-styles.jsx` opens the reference PSD and uses Photoshop's native `CpFX/PaFX` commands. Do not duplicate the source material layer itself.

Default mapping for the validated `模型0707.psd`:

- `草坪填色` from `绿化/草 拷贝`
- `灌木填色` from `绿化/gm1`
- `浅灰铺装填色` from `硬质/园路浅灰无肌理`
- `中灰铺装填色` from `硬质/园路中灰无肌理`
- `深灰铺装填色` from `硬质/园路深灰无肌理`
- `跑道塑胶填色` from `塑胶/橙黄`
- `水体填色` from `硬质/泳池马赛克`

For every mapping, also create an empty hidden template layer under `参考材质库-模型0707`. This preserves the complete reusable effects, including pattern/color overlays, shadows, glows, strokes, and bevel settings. Require `photoshop-reference-style-report.txt` to say `applied` for every source before finalization.

## Textures and finalization

- Mask `CAD-铺装排版纹理` to hardscape.
- Mask `CAD-铺装浅灰纹理` / `CAD-铺装中灰纹理` / `CAD-铺装深灰纹理` to their matching Hatch-style material groups.
- Mask `CAD-草坪纹理` to lawn and `CAD-灌木纹理` to shrub.
- Mask `CAD-水景铺装纹理` to water.
- Overlay `CAD-建筑首层` in the CAD linework group at 100% opacity.
- Mask `CAD-跑道图案纹理` to runway plastic.
- Keep `CAD-基础线稿（8图层+0000-tukuang）` at the top.
- Keep the verified thin CAD line group at 100% opacity. Thinness must come from AutoCAD's lineweight-free PDF output, never from lowering Photoshop opacity.
- Keep `参考材质库-模型0707` hidden.
- Save the PSD at A1/600dpi and generate a flattened preview from a duplicate.

## Failure rules

- Missing required CAD layer or `0000-tukuang`: stop and report the exact name.
- Do not infer a paving gray from name order or hatch density. `hard-materials.json` must map all three observed Hatch styles explicitly before any three-gray PSD is built.
- Registration bounds differ by one pixel: discard the Photoshop document; never nudge layers.
- Magic Wand reaches the page exterior or merges an unexpected region: reject and report it.
- A material boundary remains white after a clean thin-PDF rebuild: treat the CAD boundary geometry as a separate closure layer. Do not move PDFs or lower line opacity; use a centerline/closure-only helper for Magic Wand and retain the full boundary only in `CAD线稿`.
- Reference source layer is missing: stop; never substitute a similarly named layer silently.
- Reference and target dimensions differ: preserve the target A1 canvas and paste only Layer Effects.
- Photoshop/MCP times out: poll marker files because JSX may continue after the transport timeout.
- Solid hatches blacken a texture: exclude the offending CAD layer; never use the texture as the semantic fill.
- Linework looks heavy: verify `PlotWithLineweights=false` first. Lowering opacity cannot repair a thick rasterized stroke, and duplicated texture layers must not replace a correct replot.

Read [references/photoshop-magic-wand.md](references/photoshop-magic-wand.md) and [references/adversarial-review.md](references/adversarial-review.md) for implementation and QA details.
