"""Production-entry regression properties for gaps in the historical audit."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pikepdf
from PIL import Image
from hypothesis import example, given, settings, strategies as st
from scipy import ndimage

from test_a1_properties import ASSETS, MOCK_FILES, NODE, ROOT, call_main, make_report, run_js

import classify_regions
import create_layer_plan
import filter_master_pdf
import inspect_dwg
import render_js
import resolve_layers
import run_photoshop_pipeline
import run_pipeline
from _common import CLASSES, IMPORT_ROLES

sys.path.insert(0, str(ROOT / "workflow_v3"))
from studio.source import separate


CONFIG_PATH = ASSETS / "default-config.json"


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def rectangle(raster, x, y, width, height):
    raster[y:y + height, x] = raster[y:y + height, x + width - 1] = 0
    raster[y, x:x + width] = raster[y + height - 1, x:x + width] = 0


class HistoricalCadGaps(unittest.TestCase):
    @settings(max_examples=8, deadline=None)
    @given(st.text(alphabet="F012绘框", min_size=1, max_size=8), st.booleans())
    @example("F", False)
    def test_inspection_trusts_bundled_directory_and_requires_its_output(self, frame, produces_tsv):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            drawing = root / "source.dwg"
            drawing.write_bytes(b"synthetic")
            target = root / "result.json"

            def console(source, script, *unused):
                self.assertEqual(source, drawing.resolve())
                commands = script.read_text(encoding="utf-8").splitlines()
                bundled = Path(inspect_dwg.__file__).resolve().with_name("inspect_dwg.lsp")
                self.assertEqual([line for line in commands if "TRUSTEDPATHS" in line], [
                    '(setq cpv2-prior-trust (getvar "TRUSTEDPATHS"))',
                    f'(setvar "TRUSTEDPATHS" (strcat (getvar "TRUSTEDPATHS") ";{bundled.parent.as_posix()}"))',
                    '(setvar "TRUSTEDPATHS" cpv2-prior-trust)'])
                self.assertEqual([line for line in commands if line.startswith("(load ")],
                                 [f'(load "{bundled.as_posix()}")'])
                self.assertFalse(any("SECURELOAD" in line for line in commands))
                _, path, _, selected_frame, _ = next(
                    line for line in commands if line.startswith("(cpv2-inspect ")
                ).split('"')
                self.assertEqual(frame, selected_frame)
                if produces_tsv:
                    Path(path).write_text("FRAME\t1\t2\t40\t60\nLAYER\tX\t0\t1\t1\t1\nEND\t1\t0\n", encoding="utf-8")

            with patch.object(inspect_dwg, "run_accoreconsole", side_effect=console):
                if produces_tsv:
                    call_main(inspect_dwg, "--dwg", drawing, "--output", target, "--frame-layer", frame)
                    self.assertEqual(json.loads(target.read_bytes())["frame_layer"], frame)
                else:
                    with self.assertRaisesRegex(RuntimeError, "did not create the inspection manifest"):
                        call_main(inspect_dwg, "--dwg", drawing, "--output", target, "--frame-layer", frame)
                    self.assertFalse(target.exists())

    @settings(max_examples=12, deadline=None)
    @given(st.sampled_from((None, 0, 1, 19, False, 0.0, "0")),
           st.booleans(), st.booleans(), st.booleans())
    @example(0, False, False, True)
    @example(1, True, False, True)
    @example(False, True, False, True)
    @example(0.0, True, False, True)
    @example(0, True, True, False)
    def test_missing_pdf_layers_require_explicit_zero_frame_count(self, count, includes_printable, present, frame_present):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            master = root / "master.pdf"
            names = ["usable"] + (["frame"] if frame_present else []) + (["requested"] if present else [])
            with pikepdf.Pdf.new() as pdf:
                pdf.add_blank_page()
                pdf.Root.OCProperties = pikepdf.Dictionary(
                    OCGs=[pdf.make_indirect(pikepdf.Dictionary(Name=name)) for name in names],
                )
                pdf.save(master)
            resolution = root / "resolution.json"
            roles = {"texture_hard": ["requested"] + (["usable"] if includes_printable else [])}
            write_json(resolution, {"roles": roles})
            inspection = root / "drawing.json"
            detail = [{"name": "frame", "frame_entity_count": 0}]
            if count is not None:
                detail.append({"name": "requested", "frame_entity_count": count})
            write_json(inspection, {"layer_details": detail})
            out = root / "out"

            def filter_master():
                call_main(filter_master_pdf, "--master", master, "--resolved-layers", resolution,
                          "--manifest", inspection, "--output-dir", out, "--frame-layer", "frame")

            if not frame_present or (not present and (type(count) is not int or count != 0)):
                with self.assertRaisesRegex(RuntimeError, "possible frame content"):
                    filter_master()
                self.assertFalse((out / "semantic-pdfs.json").exists())
                return
            filter_master()
            records = json.loads((out / "semantic-pdfs.json").read_bytes())
            skipped = json.loads((out / "skipped-semantic-layers.json").read_bytes())
            if not (present or includes_printable):
                self.assertEqual(records, {})
                self.assertEqual(skipped["texture_hard"]["omitted_layers"], ["requested"])
                self.assertFalse((out / "texture_hard.pdf").exists())
            else:
                self.assertEqual(skipped, {})
                record = records["texture_hard"]
                self.assertEqual(record["omitted_layers"], [] if present else ["requested"])
                self.assertEqual(set(record["layers"]),
                                 {"frame"} | ({"requested"} if present else set()) |
                                 ({"usable"} if includes_printable else set()))

    @settings(max_examples=8, deadline=None)
    @given(st.integers(25, 35), st.integers(23, 34), st.integers(35, 55))
    @example(25, 23, 35)
    def test_closed_neighbor_is_excluded_when_site_role_exists(self, inset, side, interior_offset):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            site = np.full((260, 260), 255, dtype=np.uint8)
            rectangle(site, inset, inset, 167, 180)
            closed = np.full_like(site, 255)
            closed[0, 0] = closed[-1, -1] = 0
            rectangle(closed, interior_offset, 72, side, side)
            rectangle(closed, 220, 72, side, side)
            Image.fromarray(site).save(root / "site.png")
            Image.fromarray(closed).save(root / "closure.png")
            site_role = {"png": str(root / "site.png")}
            roles = {"select_all": {"png": str(root / "closure.png")}}
            output = root / "classified.json"
            for include_site in (False, True):
                if include_site:
                    roles["site_boundary"] = site_role
                write_json(root / "manifest.json", dict(roles=roles, dpi=150, size=[260, 260]))
                call_main(classify_regions, "--raster-manifest", root / "manifest.json", "--config", CONFIG_PATH,
                          "--output", output, "--preview", root / "preview.png")
                result = json.loads(output.read_bytes())
                seeds = [name["seed_600dpi"][0] / 4 for name in result["classes"]["lawn"]["regions"]]
                self.assertTrue(any(interior_offset < x < interior_offset + side for x in seeds))
                self.assertEqual(any(220 < x < 220 + side for x in seeds), not include_site)
                self.assertEqual(len(seeds), 1 if include_site else 2)

    @settings(max_examples=10, deadline=None)
    @given(st.integers(20, 35), st.integers(145, 172), st.integers(0, 3),
           st.sampled_from(("top", "right", "bottom", "left")))
    @example(25, 167, 0, "right")
    @example(25, 167, 3, "left")
    def test_closed_site_does_not_expand_to_nearby_off_site_land(self, inset, width, gap, side):
        raster = np.full((260, 260), 255, dtype=np.uint8)
        rectangle(raster, inset, inset, width, 180)
        middle_x, middle_y = inset + width // 2, inset + 90
        if side in ("top", "bottom"):
            y = inset if side == "top" else inset + 179
            raster[y, middle_x:middle_x + gap] = 255
        else:
            x = inset if side == "left" else inset + width - 1
            raster[middle_y:middle_y + gap, x] = 255
        mask, _, _ = classify_regions.dashed_site_mask(raster < 245, ndimage, np)
        expected = np.zeros_like(mask, dtype=bool)
        expected[inset:inset + 180, inset:inset + width] = True
        np.testing.assert_array_equal(mask, expected)

    @settings(max_examples=8, deadline=None)
    @given(st.permutations(("1-构筑物（墙体）", "1-构筑物(墙体)", "1-铺装边界")), st.booleans())
    def test_alias_inventory_remains_visible_for_explicit_review(self, order, alias_only):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            full, ascii_alias = "1-构筑物（墙体）", "1-构筑物(墙体)"
            layers = [name for name in order if not alias_only or name != full]
            write_json(root / "manifest.json", dict(dwg="synthetic.dwg", frame_layer="frame", layers=layers))
            call_main(resolve_layers, "--manifest", root / "manifest.json", "--config", CONFIG_PATH,
                      "--allow-required-missing", "--output", root / "resolved.json")
            call_main(create_layer_plan, "--manifest", root / "manifest.json", "--resolved-layers",
                      root / "resolved.json", "--output", root / "plan.json")
            plan = json.loads((root / "plan.json").read_bytes())
            self.assertEqual(plan["all_open_dwg_layers"], layers)
            self.assertIn(ascii_alias if alias_only else full, plan["base_lineart"]["layers"])
            self.assertEqual(plan["status"], "pending_user_confirmation")

    @settings(max_examples=12, deadline=None)
    @given(st.integers(0, 999), st.permutations(("paving", "pool", "bed")))
    @example(1, ("pool", "paving", "bed"))
    def test_water_texture_names_do_not_enter_hard_roles(self, suffix, order):
        config = json.loads(CONFIG_PATH.read_bytes())["roles"]
        names = {"paving": f"{suffix}-铺装排版", "pool": f"{suffix}-水景铺装排版",
                 "bed": f"{suffix}-水底铺装"}
        available = [names[key] for key in order]
        for role in ("evidence_hard", "texture_hard"):
            self.assertEqual(resolve_layers.resolve_role(available, config[role])[0], [names["paving"]])
        water = resolve_layers.resolve_role(available, config["evidence_water_pattern"])[0]
        self.assertEqual(set(water), {names["pool"], names["bed"]})

    @settings(max_examples=10, deadline=None)
    @given(st.integers(5, 20), st.sampled_from((75, 150, 300, 600)))
    @example(14, 150)
    def test_wide_display_stroke_does_not_control_closure_or_seeds(self, thickness, dpi):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            closure = np.full((90, 120), 255, dtype=np.uint8)
            closure[0, 0] = closure[-1, -1] = 0
            rectangle(closure, 35, 28, 42, 34)
            texture = np.full_like(closure, 255)
            texture[34:57, 40:70] = 0
            display = closure.copy()
            display[40:40 + thickness, 33:80] = 0
            for name, raster in (("closure", closure), ("texture", texture), ("display", display)):
                Image.fromarray(raster).save(root / f"{name}.png")
            roles = {"select_all": {"png": str(root / "closure.png")},
                     "evidence_hard": {"png": str(root / "texture.png")}}

            def classify():
                write_json(root / "manifest.json", dict(roles=roles, dpi=dpi, size=[120, 90]))
                call_main(classify_regions, "--raster-manifest", root / "manifest.json", "--config", CONFIG_PATH,
                          "--output", root / "out.json", "--preview", root / "preview.png")
                return json.loads((root / "out.json").read_bytes())

            expected = classify()
            roles["base_lineart"] = {"png": str(root / "display.png")}
            self.assertEqual(classify(), expected)
            region, = expected["classes"]["hard"]["regions"]
            x, y = (coordinate / expected["scale"] for coordinate in region["seed_600dpi"])
            self.assertTrue(35 < x < 76 and 28 < y < 61)

    @settings(max_examples=8, deadline=None)
    @given(st.text(alphabet="F012框", min_size=1, max_size=8), st.booleans())
    def test_unconfirmed_run_stops_before_plotting(self, frame, external_plan):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            argv = ["--dwg", "synthetic.dwg", "--output-dir", root, "--frame-layer", frame]
            if external_plan:
                argv += ["--layer-plan", root / "other.json"]
            with patch.object(run_pipeline, "run") as launch:
                with self.assertRaisesRegex(SystemExit, "Layer confirmation required"):
                    call_main(run_pipeline, *argv)
            calls = [call.args for call in launch.call_args_list]
            self.assertEqual([Path(args[0]).name for args in calls],
                             ["inspect_dwg.py", "resolve_layers.py", "create_layer_plan.py"])
            self.assertIn(frame, calls[0])
            self.assertEqual(Path(calls[-1][-1]).name, "other.json" if external_plan else "layer-plan.json")


class HistoricalRunnerGaps(unittest.TestCase):
    @settings(max_examples=9, deadline=None)
    @given(st.sets(st.sampled_from(IMPORT_ROLES[:-1])), st.booleans(), st.booleans())
    @example(set(), False, True)
    def test_optional_pdf_imports_are_only_submitted_when_available(self, optional, with_reference, nulls):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            job_path = root / "job.json"
            job = dict(class_reports_dir=str(root), workspace_open_done=str(root / "open.done"),
                       preview_jpg=str(root / "preview.jpg"), final_psd=str(root / "final.psd"),
                       pdfs={name: f"/{name}.pdf" for name in optional}, magic_wand_helper="/helper.pdf")
            if nulls:
                job["pdfs"].update({name: None for name in set(IMPORT_ROLES[:-1]) - optional})
            if with_reference:
                job.update(reference_psd="/reference.psd", style_done=str(root / "styles.done"))
            write_json(job_path, job)

            def record(_session, script, marker, _timeout):
                if script.name.startswith("photoshop-apply-") and marker.suffix == ".txt":
                    marker.write_text("\n".join(make_report(marker.stem, ["accepted"])), encoding="utf-8")

            with patch.object(run_photoshop_pipeline, "PhotoshopMcpSession") as host, \
                    patch.object(run_photoshop_pipeline, "submit", side_effect=record) as submit:
                host.return_value.__enter__.return_value.execute.return_value = {"isError": False}
                call_main(run_photoshop_pipeline, "--job", job_path, "--output-dir", root)
            scripts = [call.args[1].name for call in submit.call_args_list]
            imports = [f"photoshop-import-{name}.jsx" for name in IMPORT_ROLES
                       if name in optional or name == "magic_wand_helper"]
            styles = ["photoshop-apply-reference-styles.jsx"] if with_reference else []
            self.assertEqual(scripts, ["photoshop-open-workspace.jsx", *imports,
                                      *(f"photoshop-apply-{name}.jsx" for name in CLASSES),
                                      *styles, "photoshop-finalize.jsx"])

    @settings(max_examples=12, deadline=None)
    @given(st.sampled_from(("pdfs", *IMPORT_ROLES)), st.sampled_from((None, "", " ", 0, [], {})))
    @example("magic_wand_helper", None)
    @example("texture_water", "")
    def test_invalid_import_job_fails_before_opening_photoshop(self, role, invalid):
        if role == "pdfs" and invalid == {}:
            invalid = []
        if role not in ("pdfs", "magic_wand_helper") and invalid is None:
            invalid = 0
        with TemporaryDirectory() as directory:
            root = Path(directory)
            job_path = root / "job.json"
            job = dict(pdfs={}, magic_wand_helper="/helper.pdf")
            if role in job:
                if invalid is None:
                    del job[role]
                else:
                    job[role] = invalid
            else:
                job["pdfs"][role] = invalid
            write_json(job_path, job)
            with patch.object(run_photoshop_pipeline, "PhotoshopMcpSession") as host:
                with self.assertRaisesRegex(ValueError, role if role != "pdfs" else "PDF dictionary"):
                    call_main(run_photoshop_pipeline, "--job", job_path, "--output-dir", root)
                host.assert_not_called()


class HistoricalSurfaceGaps(unittest.TestCase):
    @settings(max_examples=10, deadline=None)
    @given(st.sampled_from(("中空线", "中空投影线", "中空边界线", "中空轮廓线", "中空")),
           st.sampled_from(("", "xref|", "xref|楼层-")), st.sampled_from(("kerb", "wall", "detail")))
    @example("中空线", "xref|", "kerb")
    def test_hollow_drawing_layer_stays_out_of_geometry_even_when_mapped(self, label, prefix, proposed):
        line = prefix + label
        known = "铺装边界"
        doc = dict(width=40, height=30, layers=[dict(name=name, enabled=True) for name in (line, known)],
                   entities=[dict(layer=line, id="hollow", kind="line", points=[[3, 3], [12, 3]]),
                             dict(layer=known, id="physical", kind="line", points=[[3, 5], [12, 5]])])
        geometry, artwork = separate(doc, {line: proposed})
        self.assertEqual([entry["id"] for batch in geometry["roles"].values() for entry in batch], ["physical"])
        self.assertFalse(any(entry["id"] == "hollow" for batch in artwork.values() for entry in batch))


@unittest.skipUnless(NODE, "offline JSX simulation requires Node.js")
class HistoricalStyleGap(unittest.TestCase):
    @settings(max_examples=12, deadline=None)
    @given(st.integers(1, 120), st.integers(121, 300), st.booleans())
    @example(1, 121, True)
    def test_style_transfer_changes_effects_without_transplanting_geometry(self, source_pixel, target_pixel, has_mask):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            job_path = root / "job.json"
            script_path = root / "style.jsx"
            job = dict(workspace_psd="/work.psd", final_psd="/final.psd", reference_psd="/reference.psd",
                       style_done="/done", style_report="/report", document_name="Landscape",
                       reference_styles={"Paint": "library/Stencil"})
            write_json(job_path, job)
            with patch("builtins.print"):
                render_js.main(["--template", str(ASSETS / "apply_reference_styles_template.jsx"),
                                "--job", str(job_path), "--output", str(script_path)])
            fixture = dict(path=job_path.resolve().as_posix(), job=job, source=source_pixel,
                           target=target_pixel, mask=has_mask)
            result = run_js(MOCK_FILES + "\nvar fixture = " + json.dumps(fixture) + ";" + """
                files[fixture.path] = JSON.stringify(fixture.job);
                function art(name, pixels, mask, effect, transform) {
                    return {name, typename: 'ArtLayer', pixels, mask, effect, transform,
                        move(group) {group.layers.push(this);}};
                }
                function group(name, layers) {return {name, typename:'LayerSet', layers, artLayers:layers, layerSets:[]};}
                var source = art('Stencil', fixture.source, 'old', 'source-effect', [90, 100]);
                var paint = art('Paint', fixture.target, fixture.mask ? 'new' : null, 'target-effect', [2, 3]);
                var holder = group('library', [source]);
                var reference = {id: 1, fullName: new File('/reference.psd'), name: 'Reference',
                                 layers:[holder], layerSets:[holder], artLayers:[]};
                var target = {id: 2, name: 'Landscape', fullName: new File('/work.psd'),
                              layers:[paint], layerSets:[], artLayers:[paint]};
                target.layerSets.add = function() {var layer = group('', []); target.layers.push(layer); return layer;};
                target.artLayers.add = function() {return art('', null, null, null, [0, 0]);};
                var app = {documents:[target, reference]}, DialogModes = {NO: 1}, ElementPlacement = {INSIDE: 1};
                var calls = [], clipboard;
                function charIDToTypeID(key) {return key;}
                function executeAction(key) {
                    var layer = app.activeDocument.activeLayer;
                    calls.push([key, layer.name]);
                    if (key === 'CpFX') clipboard = layer.effect;
                    else if (key === 'PaFX') layer.effect = clipboard;
                    else throw new Error('unexpected action: ' + key);
                }
            """ + script_path.read_text(encoding="utf-8") + """
                console.log(JSON.stringify({calls, paint, template:library.layers[0], visible:library.visible,
                                            done:files['/done'], source}));
            """)
        self.assertEqual([call[0] for call in result["calls"]], ["CpFX", "PaFX", "CpFX", "PaFX"])
        self.assertEqual((result["paint"]["pixels"], result["paint"]["mask"], result["paint"]["transform"]),
                         (target_pixel, "new" if has_mask else None, [2, 3]))
        self.assertEqual(result["paint"]["effect"], "source-effect")
        self.assertEqual(result["source"]["pixels"], source_pixel)
        self.assertEqual((result["template"]["pixels"], result["template"]["mask"],
                          result["template"]["effect"], result["visible"]), (None, None, "source-effect", False))
        self.assertEqual(result["done"], "ok=true\ncount=1")
