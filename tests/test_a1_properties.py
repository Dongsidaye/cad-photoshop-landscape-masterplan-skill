"""A1 properties using synthetic CAD and simulated Photoshop calls."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from hypothesis import example, given, settings, strategies as st
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
sys.path.insert(0, str(ROOT / "scripts"))

import classify_regions as regions
import confirm_layer_plan as confirm
import create_layer_plan as plans
import run_photoshop_pipeline as pipeline
from render_js import load_template
from resolve_layers import resolve_role
from split_hard_materials_visual import kmeans_1d
from summarize_selection_reports import CLASS_NAMES, parse_selection_report, report_classes
import summarize_selection_reports as summary


NODE = shutil.which("node")
OUTCOMES = st.lists(st.sampled_from(("accepted", "rejected", "error")), max_size=14)
SHADES = ("hard_light", "hard_medium", "hard_dark")


def call_main(module, *args):
    with patch.object(sys, "argv", [module.__name__, *map(str, args)]), redirect_stdout(io.StringIO()):
        return module.main()


def run_js(script):
    result = subprocess.run([NODE, "-"], input=script, encoding="utf-8", capture_output=True, timeout=10)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


def make_report(name, outcomes, *, legacy=False):
    lines = [f"class={name}", f"requested={len(outcomes)}"]
    lines.extend(f"region-{index:04d}={status};details=contains=accepted; and =rejected;" for index, status in enumerate(outcomes))
    lines.append(f"accepted={outcomes.count('accepted')}")
    if not legacy:
        lines += [f"rejected={outcomes.count('rejected')}", f"errors={outcomes.count('error')}"]
    return lines + ["completed=true"]


class A1CadProperties(unittest.TestCase):
    @settings(max_examples=24, deadline=None)
    @given(st.sampled_from(("Floor", "首层", "LEVEL_1")), st.booleans(), st.permutations(tuple(range(6))))
    def test_first_floor_only_expands_supported_xrefs_on_explicit_opt_in(self, native, use_alias, order):
        alias = "旧版首层"
        selected = alias if use_alias else native
        candidates = [
            selected, f"A|{selected.swapcase()}", f"B|C|{selected}",
            f"B|归档|{selected}", f"A|{selected}_2", f"归档|{selected}",
        ]
        available = [candidates[index] for index in order]
        available.append("frame")
        resolved, missing = resolve_role(available, {
            "exact": [native], "aliases": {native: [alias]}, "exclude_patterns": [r"(?:^|\|)归档\|"],
        }, first_floor=True)
        expected_xrefs = [name for name in available if name in candidates[1:3]]
        self.assertEqual(resolved, [selected, *expected_xrefs])
        self.assertEqual(missing, [])
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            dwg = folder / "source.dwg"
            dwg.write_bytes(b"synthetic DWG revision")
            manifest = dict(dwg=str(dwg), frame_layer="frame", layers=available, dwg_sha256=confirm.sha256_file(dwg))
            roles = {role: [selected] for role in ["base_lineart", *sorted(confirm.PIPELINE_REQUIRED_EXPORTS)]}
            roles["building_first_floor"] = resolved
            manifest_path, roles_path, plan_path, result_path = (folder / f"{name}.json" for name in ("manifest", "roles", "plan", "result"))
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            roles_path.write_text(json.dumps({"roles": roles}), encoding="utf-8")
            call_main(plans, "--manifest", manifest_path, "--resolved-layers", roles_path, "--output", plan_path)
            plan = json.loads(plan_path.read_bytes())
            first_floor = next(entry for entry in plan["individual_exports"] if entry["role"] == "building_first_floor")
            self.assertTrue(first_floor["include_xref_equivalents"])
            self.assertEqual(first_floor["layers"], [selected, *expected_xrefs])
            plan["status"] = "confirmed"
            first_floor["layers"] = [selected]
            for flag in (True, False, None):
                if flag is None:
                    del first_floor["include_xref_equivalents"]
                else:
                    first_floor["include_xref_equivalents"] = flag
                plan_path.write_text(json.dumps(plan), encoding="utf-8")
                call_main(confirm, "--manifest", manifest_path, "--resolved-layers", roles_path, "--layer-plan", plan_path, "--output", result_path)
                result = json.loads(result_path.read_bytes())
                added = expected_xrefs if flag else []
                self.assertEqual(result["roles"]["building_first_floor"], [selected, *added])
                decision = next(item for item in result["decisions"] if item["role"] == "building_first_floor")
                self.assertEqual(decision["auto_included_xref_equivalents"], added)

    @given(st.integers(110, 245), st.integers(8, 20), st.integers(480, 650), st.integers(10, 25))
    def test_site_area_plateau_after_opening_outer_parcel(self, early, drift, outer, growth):
        candidates = [
            ("inner", 4, early / 1000), ("inner", 8, early / 1000 * (1 + drift / 1000)),
            ("outer", 12, outer / 1000), ("outer", 16, outer / 1000 * (1 + growth / 1000)),
            ("overgrown", 24, outer / 1000 * 1.05),
        ]
        self.assertEqual(regions.choose_stable_site_candidate(candidates), candidates[2])

    @settings(max_examples=9, deadline=None)
    @given(st.integers(920, 1040), st.integers(20, 24), st.booleans())
    def test_nested_site_mask_closes_larger_dashed_ring(self, side, gap, reflect):
        lines = np.zeros((side, side), dtype=bool)
        outer, inner = side // 10, side // 3
        for inset in (outer, inner):
            lines[inset, inset:-inset] = lines[-inset - 1, inset:-inset] = True
            lines[inset:-inset, inset] = lines[inset:-inset, -inset - 1] = True
        midpoint = side // 2
        lines[outer, midpoint:midpoint + gap] = False
        lines[1, :] = True  # Registration border is not parcel evidence.
        if reflect:
            lines = lines.T[::-1]
        original = lines.copy()
        mask, radius, ratio = regions.dashed_site_mask(lines, ndimage, np)
        np.testing.assert_array_equal(lines, original)
        self.assertTrue(mask[side // 5, side // 5])
        self.assertTrue(mask[midpoint, midpoint])
        self.assertFalse(mask[0, 0] or mask[-1, -1])
        self.assertGreaterEqual(radius * 2, gap)
        self.assertEqual(ratio, mask.mean())

    @given(st.sets(st.integers(0, 335), min_size=3, max_size=3), st.tuples(*(st.integers(1, 35) for _ in range(3))))
    @example({0, 1, 2}, (35, 1, 1))
    def test_three_distinct_texture_levels_are_stable_under_permutation(self, levels, frequencies):
        expected_centers = sorted(levels)
        scores = np.repeat(expected_centers, frequencies)
        for values in (scores, scores[::-1], np.roll(scores, 5)):
            labels, centers, ranks = kmeans_1d(values, np)
            np.testing.assert_array_equal(np.sort(centers), expected_centers)
            np.testing.assert_array_equal(ranks[labels], np.searchsorted(expected_centers, values))


class A1ReportProperties(unittest.TestCase):
    @given(OUTCOMES, st.booleans(), st.booleans())
    @example(["error", "accepted", "rejected"], False, True)
    def test_one_region_one_outcome_and_errors_block_resume(self, outcomes, legacy, bom):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "hard_light.txt"
            lines = make_report(path.stem, outcomes, legacy=legacy)
            text = "\n".join(lines)
            expected = {"requested": len(outcomes), "accepted": outcomes.count("accepted"),
                        "rejected": outcomes.count("rejected"), "errors": outcomes.count("error"), "complete": True}
            self.assertEqual(parse_selection_report(text, path.stem), expected)
            path.write_text(text, encoding="utf-8-sig" if bom else "utf-8")
            self.assertEqual(pipeline.classification_completed(path), "error" not in outcomes)
            malformed = [lines[:-1], ["class=hard_dark", *lines[1:]], [*lines[:-1], "fatal=save failed", lines[-1]]]
            if outcomes:
                malformed += [lines[:2] + lines[3:], [*lines[:3], lines[2], *lines[3:]]]
                totals_only = [*lines[:2], f"accepted={outcomes.count('accepted')}", "completed=true"]
                diagnostic = parse_selection_report("\n".join(totals_only), path.stem)
                self.assertEqual(diagnostic["accepted"], outcomes.count("accepted"))
                self.assertFalse(diagnostic["complete"])
                malformed.append(totals_only)
            for changed in malformed:
                path.write_text("\n".join(changed), encoding="utf-8")
                self.assertFalse(pipeline.classification_completed(path))

    @settings(max_examples=10, deadline=None)
    @given(st.sets(st.sampled_from(SHADES)), OUTCOMES)
    def test_summary_exposes_missing_shades_and_keeps_operational_errors(self, shades, outcomes):
        with TemporaryDirectory() as temporary:
            path = Path(temporary)
            registration = path / "registration.txt"
            registration.write_text("ok=true\nregistration_bounds=1,1,20,20\n", encoding="utf-8")
            expected = tuple(name for name in CLASS_NAMES if name not in SHADES or name in shades)
            for name in expected:
                (path / f"{name}.txt").write_text("\n".join(make_report(name, outcomes)), encoding="utf-8-sig")
            self.assertEqual(report_classes(path), CLASS_NAMES if shades else expected)
            output = path / "report.json"
            def summarize():
                call_main(summary, "--reports-dir", path, "--registration-report", registration, "--output", output)
            complete = not shades or shades == set(SHADES)
            if complete:
                summarize()
            else:
                with self.assertRaises(SystemExit):
                    summarize()
            data = json.loads(output.read_bytes())
            self.assertEqual(data["reports_complete"], complete)
            self.assertEqual(data["rejected_total"], len(expected) * outcomes.count("rejected"))
            self.assertEqual(data["errors_total"], len(expected) * outcomes.count("error"))

    @settings(max_examples=14, deadline=None)
    @given(st.sampled_from(CLASS_NAMES), st.sampled_from(("missing", "older", "errors", "missing_rows", "complete")))
    def test_finalize_only_opens_workspace_with_all_current_reports(self, name, case):
        with TemporaryDirectory() as temporary:
            path = Path(temporary)
            job = path / "job.json"
            job.write_text(json.dumps(dict(class_reports_dir=str(path), workspace_open_done=str(path / "open.done"),
                                           preview_jpg=str(path / "preview.jpg"), final_psd=str(path / "final.psd"))), encoding="utf-8")
            for current in CLASS_NAMES:
                script = path / f"photoshop-apply-{current}.jsx"
                script.touch()
                report = path / f"{current}.txt"
                malformed = name == current
                if malformed and case == "missing":
                    continue
                lines = make_report(current, ["error" if malformed and case == "errors" else "rejected"])
                if malformed and case == "missing_rows":
                    del lines[2]
                report.write_text("\n".join(lines), encoding="utf-8")
                if malformed and case == "older":
                    older = min(job.stat().st_mtime, script.stat().st_mtime) - 2
                    os.utime(report, (older, older))
            with patch.object(pipeline, "PhotoshopMcpSession") as host, patch.object(pipeline, "submit") as submit:
                def run():
                    call_main(pipeline, "--job", job, "--output-dir", path, "--resume-finalize")
                if case == "complete":
                    run()
                    self.assertEqual([call.args[1].name for call in submit.call_args_list],
                                     ["photoshop-resume-workspace.jsx", "photoshop-finalize.jsx"])
                else:
                    with self.assertRaisesRegex(RuntimeError, name):
                        run()
                    host.assert_not_called()
                    submit.assert_not_called()


MOCK_FILES = """
var files = {};
function File(path) { this.fsName = String(path); }
File.prototype.open = function(mode) {
    if (mode === 'w') files[this.fsName] = '';
    return true;
};
File.prototype.read = function() { return files[this.fsName]; };
File.prototype.write = function(data) { files[this.fsName] = (files[this.fsName] || '') + data; };
File.prototype.writeln = function(data) { this.write(data + '\\n'); };
File.prototype.close = function() {};
"""


@unittest.skipUnless(NODE, "offline JSX simulation requires Node.js")
class A1PhotoshopProperties(unittest.TestCase):
    @settings(max_examples=8, deadline=None)
    @given(st.integers(1, 9))
    def test_preflight_and_workspace_scripts_cannot_close_open_documents(self, count):
        scripts = [(ASSETS / "check_workspace.jsx").read_text(encoding="utf-8")]
        scripts.extend(load_template(ASSETS / f"photoshop_{kind}_template.jsx") for kind in ("workspace", "resume_workspace"))
        result = run_js("""
            var vm = require('node:vm');
            var count = """ + str(count) + "; var scripts = " + json.dumps(scripts) + """;
            var results = scripts.map(function(script) {
                var calls = [];
                var docs = Array.from({length: count}, () => ({close() { calls.push('close'); }}));
                docs.add = function() { calls.push('add'); };
                var app = {documents: docs, open() { calls.push('open'); }, preferences: {}};
                var blocked = false;
                try { vm.runInNewContext(script, {app}); }
                catch (error) { blocked = error.message.indexOf('empty Photoshop session') !== -1; }
                return {blocked, calls};
            });
            console.log(JSON.stringify(results));
        """)
        self.assertEqual(result, [{"blocked": True, "calls": []}] * 3)

    @settings(max_examples=10, deadline=None)
    @given(st.text(alphabet="ab9- 方案", min_size=1, max_size=18), st.booleans())
    def test_workspace_import_save_as_binds_the_active_psd(self, filename, save):
        workspace = f"/work/{filename}.psd"
        import_spec = dict(role="magic_wand_helper", path="/helper.pdf", group="选区辅助", name="helper",
                           visible=False, antiAlias=False, saveWorkspace=save, marker="/import.done")
        job = dict(workspace_psd=workspace, registration_report="/registration", document_name="A1", dpi=600)
        script = load_template(ASSETS / "photoshop_import_workspace_asset_template.jsx")
        script = script.replace("__JOB_PATH__", '"/job"').replace("__WORKSPACE_IMPORT_SPEC__", json.dumps(import_spec))
        result = run_js(MOCK_FILES + 'files["/job"] = JSON.stringify(' + json.dumps(job) + ");" + """
            var Units = {PIXELS: 1}, DialogModes = {NO: 1}, BitsPerChannelType = {EIGHT: 8};
            var CropToType = {MEDIABOX: 1}, OpenDocumentMode = {RGB: 1}, SaveOptions = {DONOTSAVECHANGES: 1};
            var ElementPlacement = {PLACEATBEGINNING: 1, INSIDE: 2}, BlendMode = {NORMAL: 1};
            function PDFOpenOptions() {}
            function PhotoshopSaveOptions() {}
            var calls = [];
            var layerSet = {name: '选区辅助', typename: 'LayerSet', layers: []};
            var target = {name: 'A1', layers: [layerSet], width: {value: 100}, height: {value: 100},
                get fullName() { if (!this.bound) throw new Error('unsaved'); return new File(this.bound); },
                saveAs(file, options, asCopy) { calls.push(['saveAs', file.fsName, asCopy]); if (!asCopy) this.bound = file.fsName; },
                close() { calls.push('target.close'); }
            };
            var source = {width: target.width, height: target.height,
                activeLayer: { duplicate(doc) { calls.push(doc === target ? 'duplicate-to-target' : 'wrong-target');
                    return {move(group) { group.layers.push(this); }}; } },
                close() { calls.push('source.close'); app.documents.pop(); }
            };
            var app = {documents: [target], activeDocument: target, preferences: {},
                open() { this.documents.push(source); this.activeDocument = source; return source; }
            };
        """ + script + """
            console.log(JSON.stringify({calls, bound: target.bound || null, active: app.activeDocument === target,
                                        marker: files['/import.done'], documentCount: app.documents.length}));
        """)
        calls = ["duplicate-to-target", "source.close"]
        if save:
            calls.append(["saveAs", workspace, False])
        self.assertEqual(result, dict(calls=calls, bound=workspace if save else None, active=True,
                                      marker="ok=true\n", documentCount=1))

    @settings(max_examples=22, deadline=None)
    @given(st.sampled_from(("native", "generated", "unique_prefix", "ambiguous_prefix", "ambiguous_exact", "no_style")),
           st.sampled_from(("草坪", "Pavement", "水体")), st.booleans())
    @example("generated", "草坪", False)
    def test_style_lookup_respects_type_specificity_and_uniqueness(self, case, name, reverse):
        script = load_template(ASSETS / "apply_reference_styles_template.jsx")
        functions = script[script.index("function findPath("):script.index("function copyStyle(")]
        scenario = json.dumps(dict(testCase=case, target=name, reverse=reverse))
        result = run_js(functions + "\nvar scenario = " + scenario + ";" + """
            var path = 'materials/' + scenario.target;
            var prefix = '样式-' + scenario.target + '-来自-';
            var exact = prefix + path.replace('/', '_');
            function art(name, id) { return {name, id, typename: 'ArtLayer'}; }
            function group(name, layers) { return {name, layers, typename: 'LayerSet'}; }
            var nativeLayers = [group(scenario.target, [])];
            if (scenario.testCase === 'native') nativeLayers.push(art(scenario.target, 'native'));
            var generated = [group(exact, []), art('样式-其他-来自-materials_x', 'decoy')];
            if (['native', 'generated', 'ambiguous_exact'].includes(scenario.testCase)) generated.push(art(exact, 'exact'));
            if (['generated', 'unique_prefix', 'ambiguous_prefix'].includes(scenario.testCase)) generated.push(art(prefix + 'legacy', 'fallback'));
            if (scenario.testCase === 'ambiguous_prefix') generated.push(art(prefix + 'alternate', 'second'));
            if (scenario.testCase === 'ambiguous_exact') generated.push(art(exact, 'second'));
            if (scenario.reverse) { nativeLayers.reverse(); generated.reverse(); }
            var root = {layers: [art('materials', 'wrong-type'), group('materials', nativeLayers), group('参考材质库-模型0707', generated)]};
            var actual = findReferenceStyle(root, scenario.target, path);
            console.log(JSON.stringify(actual ? actual.id : null));
        """)
        self.assertEqual(result, {"native": "native", "generated": "exact", "unique_prefix": "fallback"}.get(case))

    @settings(max_examples=13, deadline=None)
    @given(OUTCOMES, st.booleans())
    @example(["accepted", "rejected", "error"], False)
    @example(["accepted", "rejected", "error"], True)
    def test_classification_jsx_reports_each_failed_fill_once(self, outcomes, fail_save):
        script = load_template(ASSETS / "apply_classification_template.jsx")
        specification = dict(className="hard_light", layerName="fill", group="paving", helper="closed",
                             reportPath="/report", color="#CCCCCC", bounds_tolerance=0,
                             regions=[dict(id=f"region-{i:04d}", seed_600dpi=[50 * (i + 1), 50], bounds_600dpi=[1, 1, 10, 10])
                                      for i in range(len(outcomes))])
        script = script.replace("__CLASS_SPEC__", json.dumps(specification))
        result = run_js(MOCK_FILES + "var expected = " + json.dumps(outcomes) + ";" + """
            var Units = {PIXELS: 1}, DialogModes = {NO: 1}, ElementPlacement = {INSIDE: 1};
            var PurgeTarget = {HISTORYCACHES: 1};
            function ActionReference() {}
            ActionReference.prototype.putProperty = ActionReference.prototype.putEnumerated = function() {};
            function ActionDescriptor() { this.items = {}; }
            ActionDescriptor.prototype.putObject = function(key, type, value) { this.items[key] = value; };
            ActionDescriptor.prototype.putUnitDouble = function(key, type, value) { this.items[key] = value; };
            ActionDescriptor.prototype.putReference = ActionDescriptor.prototype.putInteger = function() {};
            ActionDescriptor.prototype.putBoolean = ActionDescriptor.prototype.putDouble = ActionDescriptor.prototype.putEnumerated = function() {};
            function SolidColor() { this.rgb = {}; }
            function charIDToTypeID(id) { return id; }
            function stringIDToTypeID(id) { return id; }
            var current = 0, filled = [], saves = 0;
            function executeAction(id, desc) {
                if (desc.items['T   ']) current = Math.round(desc.items['T   '].items.Hrzn / 50) - 1;
            }
            var groupA = {name: '选区辅助', typename: 'LayerSet', layers: [{name: 'closed'}]};
            var groupB = {name: 'paving', typename: 'LayerSet', layers: []};
            var doc = {layers: [groupA, groupB], layerSets: [groupA, groupB],
                artLayers: { add() { return {move() {}, remove() {}}; } },
                selection: {deselect() {},
                    get bounds() { return [1, 1, expected[current] === 'rejected' ? 90 : 10, 10].map(value => ({value})); },
                    fill() {
                        if (expected[current] === 'error') throw new Error('fill failed\\nprobe=accepted;injected');
                        filled.push(current);
                    }
                },
                save() { if (FAIL_SAVE) throw new Error('save failed'); saves++; }
            };
            var app = {activeDocument: doc, preferences: {}, purge() {}};
        """.replace("FAIL_SAVE", json.dumps(fail_save)) + "\ntry {\n" + script + """
            } catch (error) { if (error.message !== 'save failed') throw error; }
            console.log(JSON.stringify({report: files['/report'], filled, saves}));
        """)
        self.assertEqual(result["filled"], [i for i, outcome in enumerate(outcomes) if outcome == "accepted"])
        self.assertEqual(result["saves"], 0 if fail_save else 1)
        parsed = parse_selection_report(result["report"], "hard_light")
        self.assertEqual(parsed, dict(complete=not fail_save, requested=len(outcomes), accepted=outcomes.count("accepted"),
                                     rejected=outcomes.count("rejected"), errors=outcomes.count("error")))


if __name__ == "__main__":
    unittest.main()
