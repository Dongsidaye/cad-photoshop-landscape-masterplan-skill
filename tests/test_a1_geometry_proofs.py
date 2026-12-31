"""Deterministic proofs and witnesses for the A1 geometry regressions."""
from contextlib import redirect_stdout
import io
from itertools import combinations, permutations, product
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
import pikepdf
from scipy import ndimage
from z3 import And, Real, RealVal, Solver, sat, unsat

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "workflow_v3"))

import classify_regions as regions
import confirm_layer_plan as confirm
import filter_master_pdf as pdf_filter
import resolve_hard_materials as hatches
import resolve_layers as layers
import summarize_selection_reports as summary
import verify_pdf_alignment as alignment
from split_hard_materials_visual import kmeans_1d
from studio.selection import wand
from test_a1_properties import ASSETS, MOCK_FILES, NODE, load_template, run_js

CONFIG = ASSETS / "default-config.json"
SHADES = ("hard_light", "hard_medium", "hard_dark")


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def invoke(module, *args):
    with patch.object(sys, "argv", [module.__name__, *map(str, args)]), redirect_stdout(io.StringIO()):
        module.main()


def rectangle(mask, bounds):
    left, top, right, bottom = bounds
    mask[top, left:right] = mask[bottom - 1, left:right] = True
    mask[top:bottom, left] = mask[top:bottom, right - 1] = True


def bounds(mask):
    rows, cols = np.nonzero(mask)
    return [int(cols.min()), int(rows.min()), int(cols.max()) + 1, int(rows.max()) + 1]


def classify(folder, masks):
    shape = next(iter(masks.values())).shape
    roles = {}
    for name, mask in masks.items():
        path = folder / f"{name}.png"
        Image.fromarray(np.where(mask, 0, 255).astype(np.uint8)).save(path)
        roles[name] = {"png": str(path)}
    manifest, out = folder / "rasters.json", folder / "classes.json"
    write_json(manifest, {"roles": roles, "dpi": 600, "size": list(reversed(shape))})
    invoke(regions, "--raster-manifest", manifest, "--config", CONFIG,
           "--output", out, "--preview", folder / "preview.png")
    return json.loads(out.read_bytes())


def write_pdf(path, commands, changes=None):
    with pikepdf.Pdf.new() as pdf:
        page = pdf.add_blank_page(page_size=(841 / 25.4 * 72, 594 / 25.4 * 72))
        page.Contents = pdf.make_stream(commands)
        for key, value in (changes or {}).items():
            page[key] = value
        pdf.save(path)


class A1GeometryProofs(unittest.TestCase):
    def test_exact_parcel_excludes_neighbor_in_old_expansion_belt(self):
        parcel = np.zeros((260, 260), dtype=bool)
        rectangle(parcel, (25, 25, 192, 205))
        parcel[25, 105:108] = False
        closure = np.zeros_like(parcel)
        closure[0, 0] = closure[-1, -1] = True
        rectangle(closure, (60, 76, 84, 100))
        rectangle(closure, (220, 76, 244, 100))
        exact = np.zeros_like(parcel)
        exact[25:205, 25:192] = True
        old_belt = ndimage.maximum_filter(exact, size=97)
        self.assertGreater(old_belt[77:99, 221:243].mean(), 0.5)
        actual, _, _ = regions.dashed_site_mask(parcel, ndimage, np)
        np.testing.assert_array_equal(actual, exact)
        with TemporaryDirectory() as directory:
            result = classify(Path(directory), {"select_all": closure, "site_boundary": parcel})
        [inside] = result["classes"]["lawn"]["regions"]
        self.assertEqual(result["region_count"], 1)
        self.assertTrue(60 < inside["seed_600dpi"][0] < 84)

    @unittest.skipUnless(NODE, "offline execution of JSX requires Node.js")
    def test_broken_partition_reaches_neighbor_without_touching_frame(self):
        interior = np.zeros((22, 40), dtype=bool)
        interior[3:19, 4:17] = interior[3:19, 18:36] = True
        image = np.full(interior.shape, 255, dtype=np.uint8)
        sound = wand(image, interior, [(8, 9)], tolerance=0)
        interior[10, 17] = True
        merged = wand(image, interior, [(8, 9)], tolerance=0)
        self.assertEqual(bounds(sound), [4, 3, 17, 19])
        self.assertEqual(bounds(merged), [4, 3, 36, 19])
        self.assertEqual(int(merged.sum()), 16 * (13 + 18) + 1)
        self.assertFalse(merged[0].any() or merged[-1].any() or merged[:, 0].any() or merged[:, -1].any())
        script = load_template(ASSETS / "apply_classification_template.jsx")
        check = script[script.index("function closeBounds("):script.index("function applyColorOverlay(")]
        self.assertEqual(run_js(check + f"console.log(JSON.stringify(closeBounds({bounds(merged)}, {bounds(sound)}, 3)));"),
                         False)

    @unittest.skipUnless(NODE, "offline execution of JSX requires Node.js")
    def test_equal_extrema_hide_a_same_canvas_sampling_difference(self):
        raster = np.ones((9, 9), dtype=np.uint8) * 255
        coarse = np.zeros(raster.shape, dtype=bool)
        coarse[1:8, 1:8] = True
        fine = coarse.copy()
        fine[3:6, 3:6] = False
        expected, actual = (wand(raster, mask, [(2, 2)], tolerance=0) for mask in (coarse, fine))
        self.assertEqual(int(expected.sum() - actual.sum()), 9)
        self.assertFalse(actual[4, 4])
        self.assertEqual(bounds(actual), bounds(expected))
        script = load_template(ASSETS / "apply_classification_template.jsx")
        check = script[script.index("function closeBounds("):script.index("function applyColorOverlay(")]
        self.assertEqual(run_js(check + f"console.log(JSON.stringify(closeBounds({bounds(actual)}, {bounds(expected)}, 0)));"),
                         True)

    def test_visibility_partitions_indirect_objects_even_with_repeated_names(self):
        names = ("frame", "plant", "plant", "water")
        universe = ("frame", "plant", "water", "unknown")
        for flags in product((False, True), repeat=len(universe)):
            requested = {name for name, keep in zip(universe, flags) if keep}
            with self.subTest(requested=requested), pikepdf.Pdf.new() as pdf:
                refs = [pdf.make_indirect(pikepdf.Dictionary(Name=name)) for name in names]
                pdf.Root.OCProperties = pikepdf.Dictionary(OCGs=refs, D=pikepdf.Dictionary(AS=[]))
                found, missing = pdf_filter.set_visibility(pdf, requested, pikepdf)
                default = pdf.Root.OCProperties.D
                self.assertEqual([ref.objgen for ref in default.ON],
                                 [ref.objgen for ref, name in zip(refs, names) if name in requested])
                self.assertEqual([ref.objgen for ref in default.OFF],
                                 [ref.objgen for ref, name in zip(refs, names) if name not in requested])
                self.assertEqual([ref.objgen for ref in default.Order], [ref.objgen for ref in refs])
                self.assertEqual(set(found) | set(missing), requested)
                self.assertEqual(missing, sorted(requested.difference(names)))
                self.assertNotIn("/AS", default)

    def test_fullwidth_alias_and_nested_repair_preserve_distinct_candidates(self):
        preferred, alias = "1-构筑物（墙体）", "1-构筑物(墙体)"
        spec = {"exact": [preferred], "aliases": {preferred: [alias]}}
        for available in permutations((preferred, alias, "铺装边界")):
            self.assertEqual(layers.resolve_role(list(available), spec), ([preferred], []))
            self.assertEqual(layers.resolve_role([name for name in available if name != preferred], spec), ([alias], []))

        nested = np.zeros((320, 320), dtype=bool)
        rectangle(nested, (30, 30, 290, 290))
        rectangle(nested, (95, 95, 225, 225))
        nested[30, 144:164] = False
        early = ndimage.binary_fill_holes(nested)
        self.assertTrue(early[160, 160])
        self.assertFalse(early[50, 50])
        actual, radius, _ = regions.dashed_site_mask(nested, ndimage, np)
        self.assertGreaterEqual(2 * radius, 20)
        self.assertTrue(actual[50, 50] and actual[160, 160])
        self.assertFalse(actual[0, 0])

    @unittest.skipUnless(NODE, "offline execution of JSX requires Node.js")
    def test_unequal_ink_extents_are_imported_by_direct_layer_duplication(self):
        script = load_template(ASSETS / "photoshop_import_workspace_asset_template.jsx")
        spec = dict(role="texture_hard", path="/ink.pdf", group="Material", name="Ink",
                    visible=False, antiAlias=True, saveWorkspace=False, marker="/done")
        job = dict(workspace_psd="/work.psd", document_name="A1", dpi=600, registration_report="/registration")
        script = script.replace("__JOB_PATH__", '"/job"').replace("__WORKSPACE_IMPORT_SPEC__", json.dumps(spec))
        mock = """
            var Units = {PIXELS: 1}, DialogModes = {NO: 1}, BitsPerChannelType = {EIGHT: 8};
            var CropToType = {MEDIABOX: 1}, OpenDocumentMode = {RGB: 1}, SaveOptions = {DONOTSAVECHANGES: 1};
            var ElementPlacement = {PLACEATBEGINNING: 1, INSIDE: 2}, BlendMode = {MULTIPLY: 1};
            function PDFOpenOptions() {}
            function pixelUnits(values) { return values.map(value => ({value})); }
            var original = [61, 71, 64, 73], baseline = [1, 1, 99, 99];
            var material = {name: 'Material', typename: 'LayerSet', layers: []};
            var base = {name: 'CAD-基础线稿（8图层+0000-tukuang）', typename: 'ArtLayer', bounds: pixelUnits(baseline)};
            var target = {name: 'A1', fullName: new File('/work.psd'), layers: [material, base],
                width: {value: 100}, height: {value: 100}};
            var calls = [];
            var source = {width: target.width, height: target.height, activeLayer: {
                duplicate(receiver) {
                    if (receiver !== target) throw new Error('wrong target');
                    calls.push('duplicate');
                    return {bounds: pixelUnits(original), move(group) {group.layers.push(this);}};
                }
            }, close() {app.documents.pop();}};
            var app = {documents: [target], activeDocument: target, preferences: {},
                open() {this.documents.push(source); return source;}};
        """
        result = run_js(MOCK_FILES + 'files["/job"] = JSON.stringify(' + json.dumps(job) + ");" + mock + script + """
            console.log(JSON.stringify({
                calls, layer: pixelBounds(material.layers[0]), base: pixelBounds(base), marker: files['/done']
            }));
        """)
        self.assertEqual(result, dict(calls=["duplicate"], layer=[61, 71, 64, 73],
                                      base=[1, 1, 99, 99], marker="ok=true\n"))
        # A paste centred at canvas centre would shift the ink centre by nonzero amounts.
        self.assertEqual([50 - (61 + 64) / 2, 50 - (71 + 73) / 2], [-12.5, -22.0])

    def test_broad_paving_match_alone_would_consume_water(self):
        config = json.loads(CONFIG.read_bytes())["roles"]
        ordinary = {"1-铺装排版", "02-铺装排版"}
        water = {"1-水景铺装排版", "02-水底铺装"}
        for order in permutations(sorted(ordinary | water)):
            for role in ("evidence_hard", "texture_hard"):
                spec = config[role]
                broad = {key: val for key, val in spec.items() if key != "exclude_patterns"}
                broad_members = set(layers.resolve_role(list(order), broad)[0])
                self.assertIn("1-水景铺装排版", broad_members)
                self.assertEqual(set(layers.resolve_role(list(order), spec)[0]), ordinary)
            self.assertEqual(set(layers.resolve_role(list(order), config["evidence_water_pattern"])[0]), water)

    def test_lawn_and_shrub_survive_layout_transposition(self):
        closed = np.zeros((85, 125), dtype=bool)
        closed[0, 0] = closed[-1, -1] = True
        rectangle(closed, (10, 20, 50, 67))
        rectangle(closed, (72, 20, 112, 67))
        lawn, shrub = np.zeros_like(closed), np.zeros_like(closed)
        lawn[28:55, 20:41] = True
        shrub[28:55, 83:102] = True
        source = {"select_all": closed, "evidence_lawn": lawn, "evidence_lawn_pattern": lawn,
                  "evidence_shrub": shrub, "evidence_shrub_pattern": shrub}
        with TemporaryDirectory() as directory:
            for transpose in (False, True):
                masks = {name: mask.T if transpose else mask for name, mask in source.items()}
                result = classify(Path(directory), masks)
                self.assertEqual(result["region_count"], 2)
                for name, (lo, hi) in (("lawn", (10, 50)), ("shrub", (72, 112))):
                    [item] = result["classes"][name]["regions"]
                    self.assertTrue(lo < item["seed_600dpi"][int(transpose)] < hi)
                    self.assertGreater(item["evidence_counts"][name], 0)

    def test_smaller_runway_evidence_beats_stronger_generic_hardscape(self):
        closed = np.zeros((90, 120), dtype=bool)
        closed[0, 0] = closed[-1, -1] = True
        rectangle(closed, (20, 20, 100, 70))
        hard, runway = np.zeros_like(closed), np.zeros_like(closed)
        hard[25:65, 25:95] = True
        runway[37:46, 49:64] = True
        with TemporaryDirectory() as directory:
            masks = {"select_all": closed, "evidence_hard": hard}
            control = classify(Path(directory), masks)
            masks["evidence_runway"] = runway
            with_runway = classify(Path(directory), masks)
        [previous] = control["classes"]["hard"]["regions"]
        [current] = with_runway["classes"]["runway"]["regions"]
        self.assertEqual((current["bounds_600dpi"], current["seed_600dpi"]),
                         (previous["bounds_600dpi"], previous["seed_600dpi"]))
        self.assertGreater(current["evidence_counts"]["hard"], 5 * current["evidence_counts"]["runway"])
        self.assertEqual(with_runway["classes"]["hard"]["regions"], [])

    def test_wide_display_line_splits_its_raster_but_cannot_split_the_job(self):
        closed = np.zeros((110, 120), dtype=bool)
        closed[0, 0] = closed[-1, -1] = True
        rectangle(closed, (20, 20, 100, 90))
        display, texture = closed.copy(), np.zeros_like(closed)
        display[40:55, 19:102] = True
        texture[25:84, 25:95] = True
        image = np.full(closed.shape, 255, dtype=np.uint8)
        intact = wand(image, ~closed, [(34, 32)], tolerance=0)
        displayed = wand(image, ~display, [(34, 32)], tolerance=0)
        self.assertTrue(intact[70, 50])
        self.assertFalse(displayed[70, 50])
        with TemporaryDirectory() as directory:
            masks = {"select_all": closed, "evidence_hard": texture}
            control = classify(Path(directory), masks)
            masks["base_lineart"] = display
            preserved = classify(Path(directory), masks)
        [original] = control["classes"]["hard"]["regions"]
        [rendered] = preserved["classes"]["hard"]["regions"]
        self.assertEqual((rendered["bounds_600dpi"], rendered["seed_600dpi"]),
                         (original["bounds_600dpi"], original["seed_600dpi"]))

    def test_every_small_hatch_ownership_relation_against_exact_cover(self):
        material_names = ("light", "medium", "dark")
        # Two differently styled entities share a pattern, and one occurs twice.
        manifest_rows = [{"layer": "H", "pattern": tag, "solid": 0, "style": style}
                         for tag, style in (("paver", 0), ("paver", 1), ("brick", 0), ("paver", 0))]
        styles = ("paver|solid=0|style=0", "paver|solid=0|style=1", "brick|solid=0|style=0")
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            manifest, config, output = (folder / f"{name}.json" for name in ("dwg", "config", "result"))
            write_json(manifest, {"hatches": manifest_rows})
            for relation in product(range(8), repeat=3):
                owners = [{material for idx, material in enumerate(material_names) if mask & (1 << idx)}
                          for mask in relation]
                expected = {name: {style for style, owner in zip(styles, owners) if name in owner}
                            for name in material_names}
                valid = all(len(owner) == 1 for owner in owners) and all(expected.values())
                config_data = {"source_layer": "h"}
                for name in material_names:
                    config_data[name] = {"patterns": sorted(expected[name]), "reference_style": name, "color": "#abcdef"}
                write_json(config, {"hard_materials": config_data})
                with self.subTest(relation=relation):
                    if not valid:
                        with self.assertRaises(RuntimeError):
                            invoke(hatches, "--manifest", manifest, "--config", config, "--output", output)
                        continue
                    for rows in (manifest_rows, manifest_rows[::-1]):
                        write_json(manifest, {"hatches": rows})
                        invoke(hatches, "--manifest", manifest, "--config", config, "--output", output)
                        result = json.loads(output.read_bytes())
                        self.assertEqual({key: set(value["styles"]) for key, value in result["materials"].items()},
                                         expected)
                        self.assertEqual({row["style"]: row["count"] for row in result["observed"]},
                                         dict(zip(styles, (2, 1, 1))))

    def test_physical_hatch_pdf_detects_rotation_and_box_changes(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            master, hatch, manifest, report = (folder / name for name in ("master.pdf", "hatch.pdf", "roles.json", "report.json"))
            write_pdf(master, b"20 20 m 40 40 l S")
            write_json(manifest, {"hard_dark": {"pdf": str(hatch), "registration_layer": "project frame",
                                                "layers": ["project frame", "hatch"]}})
            args = ("--master", master, "--semantic-manifest", manifest, "--output", report)
            write_pdf(hatch, b"20 20 m 40 40 l S")
            invoke(alignment, *args)
            for field, value in (("/Rotate", 90), ("/CropBox", [1, 0, 2340, 1660]),
                                 ("/MediaBox", [1, 0, 2340, 1660])):
                with self.subTest(field=field):
                    write_pdf(hatch, b"20 20 m 40 40 l S", {field: value})
                    with self.assertRaisesRegex(SystemExit, "hard_dark: page geometry differs"):
                        invoke(alignment, *args)
                    data = json.loads(report.read_bytes())
                    self.assertFalse(data["ok"])
                    self.assertIn("hard_dark: page geometry differs from master", data["errors"])

    def test_sparse_ink_bbox_is_not_a_registration_signature(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            master, sparse, manifest, report = (folder / name for name in ("master.pdf", "sparse.pdf", "roles.json", "report.json"))
            dense_line = (10, 20, 2000, 1550)
            sparse_line = (960, 725, 975, 738)
            for path, (left, top, right, bottom) in ((master, dense_line), (sparse, sparse_line)):
                write_pdf(path, f"{left} {top} m {right} {bottom} l S".encode("ascii"))
            self.assertGreater(dense_line[2] - dense_line[0], 100 * (sparse_line[2] - sparse_line[0]))
            item = {"pdf": str(sparse), "registration_layer": "frame", "layers": ["frame", "green"]}
            write_json(manifest, {"lawn": item})
            args = ("--master", master, "--semantic-manifest", manifest, "--output", report)
            invoke(alignment, *args)
            self.assertTrue(json.loads(report.read_bytes())["ok"])
            item["layers"].remove("frame")
            write_json(manifest, {"lawn": item})
            with self.assertRaisesRegex(SystemExit, "registration layer .* is not visible"):
                invoke(alignment, *args)

    def test_first_floor_native_alias_and_matching_xrefs_are_distinct(self):
        spec = {"exact": ["Floor"], "aliases": {"Floor": ["Legacy"]}, "exclude_patterns": [r"^archive\|"]}
        primary = ["Floor", "Legacy"]
        references = ["a|fLOOR", "b|nested|Legacy", "archive|Floor", "a|Floor_notes"]
        for native, alias in product((False, True), repeat=2):
            present = [name for has, name in zip((native, alias), primary) if has]
            chosen = "Floor" if native else "Legacy" if alias else None
            for order in permutations(references):
                selected, missing = layers.resolve_role([*order, *present], spec, first_floor=True)
                self.assertEqual(set(selected), set(order).intersection(references[:2]) | set(present[:1]))
                self.assertEqual(missing, [] if chosen else ["Floor"])
                if not chosen:
                    continue
                expected = [references[int(chosen == "Legacy")]]
                self.assertEqual(confirm.include_xref_equivalents([chosen], selected),
                                 ([chosen, *expected], expected))

        with TemporaryDirectory() as directory:
            folder = Path(directory)
            dwg = folder / "source.dwg"
            dwg.write_bytes(b"synthetic")
            manifest, resolved, plan, out = (folder / f"{name}.json" for name in ("dwg", "resolved", "plan", "out"))
            identity = {"dwg": str(dwg), "dwg_sha256": confirm.sha256_file(dwg), "frame_layer": "frame"}
            write_json(manifest, dict(identity, layers=[*primary, *references, "frame"]))
            roles = {item: ["Floor"] for item in confirm.PIPELINE_REQUIRED_EXPORTS}
            roles["building_first_floor"] = ["Floor", *references[:2]]
            write_json(resolved, {"roles": roles})
            entries = [dict(role=role, enabled=True, layers=["Floor"]) for role in sorted(roles)]
            first_floor = next(item for item in entries if item["role"] == "building_first_floor")
            for flag in (None, False, 1, True):
                first_floor.pop("include_xref_equivalents", None)
                if flag is not None:
                    first_floor["include_xref_equivalents"] = flag
                write_json(plan, dict(identity, status="confirmed", base_lineart={"layers": ["frame"]},
                                      individual_exports=entries))
                invoke(confirm, "--manifest", manifest, "--resolved-layers", resolved, "--layer-plan", plan, "--output", out)
                included = json.loads(out.read_bytes())["roles"]["building_first_floor"]
                self.assertEqual(included, ["Floor", "a|fLOOR"] if flag is True else ["Floor"])

    def test_stable_outer_plateau_has_no_later_jump_in_stated_envelope(self):
        early, early_next, outer, outer_next, last = [Real(name) for name in ("early", "en", "outer", "on", "last")]
        q = RealVal
        premises = (early >= q(".11"), early <= q(".24"), early_next >= early,
                    early_next <= early * q("1.02"), outer >= q(".48"), outer <= q(".64"),
                    outer_next >= outer, outer_next <= outer * q("1.025"),
                    last >= outer_next, last <= outer * q("1.05"))
        solver = Solver()
        solver.add(*premises)
        self.assertEqual(solver.check(), sat)
        jumps = [And(b - a > q(".05"), b - a > q(".15") * a)
                 for a, b in zip((early, early_next, outer, outer_next), (early_next, outer, outer_next, last))]
        for index, jump in enumerate(jumps):
            solver.push()
            solver.add(jump if index != 1 else ~jump)
            self.assertEqual(solver.check(), unsat)
            solver.pop()
        solver.add(outer_next - outer > q(".03") * outer)
        self.assertEqual(solver.check(), unsat)
        for initial, final, delta in product((0.11, 0.24), (0.48, 0.64), (0, 0.025)):
            ratios = [initial, initial * 1.02, final, final * (1 + delta), final * 1.05]
            candidates = [(index, 4 * (index + 1), ratio) for index, ratio in enumerate(ratios)]
            self.assertEqual(regions.choose_stable_site_candidate(candidates), candidates[2])

    def test_largest_open_component_can_be_the_interior(self):
        line = np.zeros((100, 100), dtype=bool)
        rectangle(line, (6, 6, 94, 94))
        expected = np.zeros_like(line)
        expected[8:92, 8:92] = True
        self.assertGreater(expected.sum(), line.size // 2)
        result = regions.enclosed_mask(line, ndimage, np)
        np.testing.assert_array_equal(result, expected)

    def test_thickened_open_line_meets_area_cutoff_without_enclosure(self):
        line = np.zeros((160, 160), dtype=bool)
        line[40, 30:131] = True
        thick = ndimage.maximum_filter(line, size=25)
        self.assertGreater(thick.mean(), 0.10)
        self.assertLess(thick.mean(), 0.90)
        np.testing.assert_array_equal(ndimage.binary_fill_holes(thick), thick)
        with self.assertRaisesRegex(RuntimeError, "did not form a plausible closed interior"):
            regions.dashed_site_mask(line, ndimage, np)
        ring = np.zeros_like(line)
        rectangle(ring, (30, 40, 131, 121))
        ring[40, 76:80] = False
        mask, _, _ = regions.dashed_site_mask(ring, ndimage, np)
        self.assertTrue(mask[80, 80])
        self.assertFalse(mask[0, 0])

    def test_three_scores_are_the_unique_zero_loss_monotone_partition(self):
        for scores in combinations(range(5), 3):
            for frequencies in product((1, 2, 5), repeat=3):
                values = np.repeat(scores, frequencies)
                winner = None
                for first, second in combinations(range(1, len(values)), 2):
                    groups = (values[:first], values[first:second], values[second:])
                    if all(group.min() == group.max() for group in groups):
                        self.assertIsNone(winner)
                        winner = [group[0] for group in groups]
                self.assertEqual(winner, list(scores))
                shuffled = values[np.argsort(np.arange(len(values)) % 2, kind="stable")]
                indices, centers, ranks = kmeans_1d(shuffled, np)
                np.testing.assert_array_equal(np.sort(centers), winner)
                np.testing.assert_array_equal(ranks[indices], np.searchsorted(winner, shuffled))
        skewed = np.array([0] * 20 + [1, 2])
        self.assertEqual(len(set(np.quantile(skewed, [0.2, 0.5, 0.8]))), 1)
        assigned, _, _ = kmeans_1d(skewed, np)
        self.assertEqual(len(set(assigned)), 3)
        for scores in ((1,), (1, 4)):
            with self.assertRaisesRegex(RuntimeError, "fewer than three"):
                kmeans_1d(np.repeat(scores, 5), np)

    def test_three_shade_summary_preserves_distinct_operational_outcomes(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            registration, out = folder / "registration.txt", folder / "result.json"
            registration.write_text("ok=true\nregistration_bounds=1,1,20,20\n", encoding="utf-8")
            args = ("--reports-dir", folder, "--registration-report", registration, "--output", out)
            legacy_classes = set(summary.CLASS_NAMES).difference(SHADES)
            for name in legacy_classes:
                (folder / f"{name}.txt").write_text(
                    f"class={name}\nrequested=1\nr=accepted;ok\naccepted=1\ncompleted=true\n", encoding="utf-8")
            outcomes = ("rejected", "error", "error")
            for flags in product((False, True), repeat=3):
                observed = set()
                for present, shade, outcome in zip(flags, SHADES, outcomes):
                    report = folder / f"{shade}.txt"
                    if not present:
                        report.unlink(missing_ok=True)
                        continue
                    observed.add(shade)
                    report.write_text(f"class={shade}\nrequested=1\nr={outcome};detail\naccepted=0\n"
                                      f"rejected={int(outcome == 'rejected')}\nerrors={int(outcome == 'error')}\ncompleted=true\n",
                                      encoding="utf-8")
                if 0 < len(observed) < 3:
                    with self.assertRaisesRegex(SystemExit, "Missing or incomplete classification reports"):
                        invoke(summary, *args)
                else:
                    invoke(summary, *args)
                result = json.loads(out.read_bytes())
                expected = legacy_classes | (set(SHADES) if observed else set())
                self.assertEqual(set(result["classes"]), expected)
                self.assertEqual(result["reports_complete"], len(observed) in (0, 3))
                self.assertEqual(result["accepted_total"], len(legacy_classes))
                self.assertEqual(result["rejected_total"], int(flags[0]))
                self.assertEqual(result["errors_total"], sum(flags[1:]))
                for shade in set(SHADES).intersection(expected):
                    self.assertEqual(result["classes"][shade]["complete"], shade in observed)
