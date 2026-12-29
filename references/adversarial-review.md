# Adversarial Review

## AutoLISP trusted paths

- Risk: AutoCAD Core Console can refuse bundled LISP files when the skill directory is not already trusted, leaving the inspection or plot command undefined while the process still exits with code 0.
- Trigger: `SECURELOAD` is enabled and the skill is installed outside AutoCAD's configured trusted directories.
- Worst case: no layer manifest or PDF is produced, or a stale artifact is mistaken for a new result.
- Mitigation: add only the bundled LISP directory to `TRUSTEDPATHS` for the isolated Core Console process, retain `SECURELOAD`, write a UTF-8 console log beside every generated script, and still require the expected output file to exist.

## Source DWG mutation

- Risk: Core Console commands change drawing or system state and a localized quit prompt saves those changes back to the user's source DWG.
- Trigger: a script opens the original file directly and answers the discard prompt incorrectly, or exits at end-of-file while the drawing remains modified.
- Worst case: the validation workflow changes project data, invalidates its own revision fingerprint, or leaves a misleading `.bak` beside the drawing.
- Mitigation: operate only on a uniquely named sibling copy so relative Xrefs still resolve, explicitly confirm discard on quit, remove only the generated copy and its sidecars, and hash the untouched source before plotting.

## Empty or out-of-frame requested layers

- Risk: a user-confirmed layer exists in the DWG table but AutoCAD omits it from the layered PDF because it is empty or has no objects inside `0000-tukuang`.
- Trigger: project templates retain unused layers, or design annotations exist only outside the final plot frame.
- Worst case: the pipeline either aborts unnecessarily or silently claims the layer was exported.
- Mitigation: record total and frame-intersecting entity counts during inspection; omit only layers with zero frame entities, write them to `skipped-semantic-layers.json`, and fail when a missing PDF layer may contain in-frame geometry.

## Plot-frame exterior classified as landscape

- Risk: closed roads, neighboring parcels, or annotation rectangles inside the A1 frame receive the green fallback even though they are outside the project site.
- Trigger: `0000-tukuang` is larger than the design redline and semantic evidence is absent in exterior closed regions.
- Worst case: large off-site areas become lawn or paving and dominate the final plan.
- Mitigation: export a hidden `site_boundary` role, choose its largest closed interior, add the same boundary to the unified Magic Wand helper, and reject classified regions whose area is not predominantly inside that mask.

## 1. Internal selection leakage

- Trigger: an open CAD boundary joins two internal regions but the merged selection does not touch the page edge.
- Worst result: hardscape receives green or water styling while passing the automatic edge guard.
- Exploit/path: a one-pixel gap in an antialiased boundary is enough.
- Mitigation: inspect helper/base overlays at 100%, commit small passes, and repair the DWG before accepting merged regions.

## 2. PDF Optional Content compatibility

- Trigger: a PDF importer ignores OCG default visibility or flattens all CAD layers.
- Worst result: helper PDFs contain unrelated lines and Magic Wand selects the wrong region despite identical page boxes.
- Exploit/path: opening semantic PDFs in a renderer that does not honor `OCProperties/D`.
- Mitigation: validate the actual target Photoshop version visually; if it fails, print separate native PDFs with the exact same `0000-tukuang` window and plot settings.

## 3. A1 600 dpi resource pressure

- Trigger: eight 19867 x 14033 pixel PDF imports plus masks and compatibility composites.
- Worst result: Photoshop stalls, disk fills, or a transport timeout is mistaken for failure and the job is duplicated.
- Exploit/path: low scratch-disk capacity or repeated retries.
- Mitigation: poll Photoshop state and output files after timeout, estimate scratch space before import, and keep preview generation in a flattened duplicate.

## 4. Solid CAD hatches in texture roles

- Trigger: a layer matched by `铺装排版`, `水`, or planting patterns contains solid fills rather than line texture.
- Worst result: Multiply layers blacken the plan and obscure semantic colors.
- Exploit/path: broad regex matching imports an unexpected hatch layer.
- Mitigation: keep textures independent from fills, default them to low opacity, and blacklist offending layers per project configuration.

## 5. Open or duplicated semantic layers

- Trigger: aliases such as full-width and ASCII parentheses coexist, or building polylines are not closed.
- Worst result: omitted geometry or page-edge selection leakage prevents complete building coverage.
- Trigger: a namespaced XREF layer such as `xref|0-建筑首层` is resolved but removed from the confirmed export.
- Worst result: the final PSD contains building footprints without the required first-floor linework overlay.
- Mitigation: keep `include_xref_equivalents=true` for `building_first_floor` unless the user explicitly excludes those layers.

- Trigger: the site-boundary layer contains nested closed outlines inside the outer red line.
- Worst result: a large core area is treated as a hole and never reaches Magic Wand classification, while `unknown_count` misleadingly remains zero.
- Mitigation: fill nested holes after selecting the repaired outer site component and visually reject any classification preview with large interior white gaps.
- Exploit/path: split geometry across duplicate layer names or tiny endpoint gaps.
- Mitigation: report all available aliases in the manifest, treat leak failures as CAD QA findings, and never bridge gaps by shifting Photoshop layers.

## 6. Clipboard-centering drift

- Trigger: transparent PDF layers with different nontransparent bounds are copied and pasted through Photoshop's clipboard.
- Worst result: every layer has the same A1 canvas metadata but its raster content is centered independently and becomes visibly misregistered.
- Exploit/path: a sparse texture helper and a dense base lineart produce different clipboard bounds.
- Mitigation: force `0000-tukuang` visible in every semantic PDF, duplicate layers directly between equal-size documents, and reject any imported layer whose registration bounds differ by one pixel.

## 7. Cross-class evidence contamination

- Trigger: broad matches such as `铺装排版` also include `水景铺装排版`, or paving hatches cross a grass boundary.
- Worst result: large planting areas become gray hardscape or water becomes ordinary paving.
- Exploit/path: a legal CAD layer name satisfies more than one regular expression.
- Mitigation: use explicit exclusions, separate boundary evidence from pattern evidence, and give closed grass/water interiors priority over nearby line density.

## 8. Analysis/Photoshop raster disagreement

- Trigger: 150 dpi morphology closes a gap that remains open after Photoshop imports the PDF at 600 dpi, or vice versa.
- Worst result: the analysis predicts a local region while Magic Wand selects the page exterior or a merged region.
- Exploit/path: subpixel gaps, antialiasing, and very thin CAD lineweights.
- Mitigation: compare every Photoshop selection bounds with the predicted bounds; reject mismatches and retain the per-class report for CAD repair.

## 9. Reference PSD geometry contamination

- Trigger: copying a styled reference layer instead of copying only its Layer Effects.
- Worst result: old-project masks or artwork appear over the new plan while looking plausibly styled.
- Exploit/path: normal layer duplication preserves pixels, masks, transforms, and effects together.
- Mitigation: transfer with `CpFX/PaFX`, keep CAD masks untouched, and store styles on empty hidden template layers.

## 10. Lawn/shrub semantic collapse

- Trigger: generic green matching combines grass, patterned hedge, flower border, and terrain layers.
- Worst result: the plan loses the reference PSD's light-lawn/dark-shrub hierarchy.
- Exploit/path: broad `草坪|模纹绿篱|花境|terrain` matching into one role.
- Mitigation: classify lawn and shrub separately and produce independent masks, texture layers, and style mappings.

## 11. Baked AutoCAD lineweights

- Trigger: the `-PLOT` response enables object/CTB lineweights when creating the master PDF.
- Worst result: every semantic PDF imports with thick strokes; reducing Photoshop opacity only makes strokes pale, not thin.
- Exploit/path: a single `Y` response after the CTB prompt silently bakes lineweights into all derived PDFs.
- Mitigation: set `PlotWithLineweights=false` in both the layout and command-line response, compare raster ink density, and replace visible CAD layers from the same thin master without moving masks.

## 12. Runway misclassification

- Trigger: `1-跑道图案` is absorbed by generic hardscape evidence.
- Worst result: running-track surfaces receive gray paving material rather than colored plastic.
- Exploit/path: the same closed region carries both paving boundaries and runway hatch/pattern lines.
- Mitigation: give runway evidence a distinct class before hardscape, create a `塑胶` group, and transfer the validated `塑胶/橙黄` reference style.

## 13. Wide CAD boundary voids

- Trigger: a plotted boundary is geometrically wide, for example a wide polyline or a double paving edge, even when `PlotWithLineweights=false`.
- Worst result: Magic Wand correctly selects the material interior but leaves an equal-width white corridor around every boundary, which can be mistaken for a Photoshop alignment or opacity defect.
- Exploit/path: replacing only the visible CAD line PDF after initial selection leaves the same visual defect and hides the actual CAD closure problem.
- Mitigation: rebuild masks from the thin master PDF, then split full display boundary linework from centerline/closure-only Magic Wand helpers. Do not translate PDFs, lower opacity, or blindly expand a material mask across neighboring classes.

## 14. Hatch-style color guessing

- Trigger: all paving hatches live on `1-铺装排版`, but the workflow assigns light, medium, and dark material merely by the order of observed patterns.
- Worst result: a dark paving hatch receives the light-gray reference style while still appearing geometrically aligned, making the error hard to spot.
- Exploit/path: a new Hatch style is added or a CAD editor reorders the objects.
- Mitigation: collect `PatternName`, solid flag, and hatch style from the DWG; require every observed style to be mapped once in `hard-materials.json` before creating the PSD.

## 15. Object-isolated PDF drift

- Trigger: per-style paving evidence is printed with a different page setup, frame visibility, or plot window than the master PDF.
- Worst result: the three hardscape masks align internally but not with the visible base linework.
- Exploit/path: exporting a selected object through clipboard or an arbitrary extents plot.
- Mitigation: isolate Hatch entities only temporarily, retain `0000-tukuang`, and use the identical native A1 window for every PDF; run page-box registration validation before Photoshop import.

## 16. Missing first-floor drawing layer

- Trigger: `0-建筑首层` is absent and a project stores the same semantics under an older information layer.
- Worst result: building labels are silently omitted or an unrelated floor is overlaid.
- Exploit/path: a broad `建筑` regex matches an elevation or annotation layer.
- Mitigation: use `0-建筑首层` as the canonical role, allow only explicit compatibility aliases, and record the resolved source layer in the semantic manifest.

## 17. Reference PSD memory exhaustion

- Risk: the target A1/600dpi PSD and a multi-gigabyte reference PSD must coexist while Photoshop copies Layer Effects.
- Trigger: the reference contains many hidden pixel layers, smart objects, channels, or compatibility composites and Photoshop scratch space is limited.
- Worst case: Photoshop aborts after all Magic Wand classes were computed, or the user repeats the full CAD pipeline and loses hours.
- Existing exploit/path: supplying an intentionally oversized or corrupt reference PSD can force repeated out-of-memory failures.
- Mitigation: save the workspace after every completed class, use `--resume-finalize`, and prefer a lightweight style-only PSD that keeps only the seven required source paths.

## 18. Visual three-gray semantic ambiguity

- Risk: paving-line density is a visual feature, not proof of the intended material tone.
- Trigger: a dark material uses a sparse large-format hatch, a light material uses a dense small-format hatch, or multiple scales share one pattern.
- Worst case: geometry remains perfectly aligned while light, medium, and dark material styles are systematically swapped.
- Existing exploit/path: a single additional dense hatch can move the three cluster centers and silently relabel many regions.
- Mitigation: retain cluster centers and the three-gray preview, require design review before final acceptance, and switch to explicit Hatch-style mapping whenever CAD metadata is reliable.

## 19. Stale resume reports

- Risk: `--resume-workspace` treats a completed class report as evidence that the corresponding fill already exists in the saved workspace.
- Trigger: reports are copied from another run, the workspace is manually replaced, or a user edits output files independently.
- Worst case: a class is skipped and disappears from the final PSD even though the command reports a successful resume.
- Existing exploit/path: placing a text file containing `accepted=` under the expected report name can force a class to be skipped.
- Mitigation: use a unique output directory per DWG revision, keep workspace and reports together, and inspect the layer tree before resuming. A future version should bind reports to the workspace hash.

## 20. Trusted AutoLISP directory injection

- Risk: the workflow adds the bundled LISP directory to AutoCAD trusted paths for the Core Console session.
- Trigger: another local process can modify repository LISP files between source review and execution.
- Worst case: arbitrary AutoLISP commands execute with the desktop user's permissions and can read or modify accessible project files.
- Existing exploit/path: replace `inspect_dwg.lsp` or `prepare_plot.lsp` in a writable checkout before the job starts.
- Mitigation: keep the repository private, restrict write access, review Git status before production runs, and execute only resolved LISP paths inside the checked skill directory. Signed release artifacts would further reduce this risk.

## 21. Aggregate ink-bounds false alignment failure

- Risk: a sparse semantic layer and dense base linework have different nontransparent pixel bounds even when their PDF coordinates are perfectly registered.
- Trigger: the base contains geometry near the plot edge while a building, texture, or helper layer contains only interior geometry plus the common frame.
- Worst case: Photoshop rejects every sparse layer, and an operator may be tempted to paste or nudge it manually to bypass QA.
- Existing exploit/path: adding one valid line near a page edge changes the aggregate layer bounds and forces a false failure.
- Mitigation: validate identical PDF page boxes, rotation, 600 dpi canvas dimensions, direct layer duplication, and the declared common frame. Record aggregate content bounds for diagnostics only; never use them as the registration equality test.

## 22. Texture-mask transaction rollback

- Risk: a valid class fill and an optional CAD texture mask are created in one long Photoshop transaction.
- Trigger: Photoshop reports that the `Mk` layer-mask command is unavailable for the imported texture layer after hundreds of Magic Wand regions have already passed.
- Worst case: the class report is lost and the whole selection pass must run again even though only the decorative texture mask failed.
- Existing exploit/path: change the texture layer type or active channel so mask creation is unavailable at the final step.
- Mitigation: save semantic fills independently, then place already-isolated CAD texture PDFs in their semantic groups during finalization. Treat any additional texture masking as a separate recoverable operation.

## 23. Reference PSD hierarchy drift

- Risk: a reference PSD may be an original design file or a prior skill output whose effects were moved into a hidden material library.
- Trigger: style transfer searches only the original layer path, such as `green/lawn`, while the reference stores an empty style template named `style-target-from-source`.
- Worst case: all seven material mappings fail after every Magic Wand region has already been processed.
- Existing exploit/path: replace the reference with a visually identical generated PSD that has a different layer hierarchy.
- Mitigation: search the configured source path first, then search the generated library by exact template name or a unique target-specific prefix; preserve the workspace so finalization can resume without repeating selections.

## 24. Save-as-copy workspace trap

- Risk: Photoshop can write a PSD copy while leaving the active newly-created document without a file path.
- Trigger: `Document.saveAs` is called with `asCopy=true`, followed by a later `doc.save()` in a classification step.
- Worst case: the first class completes in memory but fails at save time with an unsaved-document error, wasting the selection pass.
- Existing exploit/path: any clean output directory triggers the condition because the workspace begins as a new document.
- Mitigation: save the workspace with `asCopy=false`, then use the saved workspace path for all resume operations.
