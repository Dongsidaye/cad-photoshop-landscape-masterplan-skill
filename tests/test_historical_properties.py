"""Historical A1 regressions tested with temporary files and offline host doubles."""

from __future__ import annotations

import hashlib
import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from hypothesis import example, given, settings, strategies as st

from test_a1_properties import ASSETS, MOCK_FILES, NODE, call_main, run_js

import inspect_dwg as inspection
import install_skill as installer
import render_js
from summarize_selection_reports import parse_selection_report


LABEL = st.text(alphabet="abcdefghijk123456789-图层", min_size=1, max_size=12)
REVISIONS = st.tuples(st.binary(max_size=48), st.binary(max_size=48))
TEXTURES = {
    "CAD-铺装排版纹理": ("硬质", 13),
    "CAD-铺装浅灰纹理": ("浅灰铺装", 24),
    "CAD-铺装中灰纹理": ("中灰铺装", 24),
    "CAD-铺装深灰纹理": ("深灰铺装", 24),
    "CAD-跑道图案纹理": ("塑胶", 14),
    "CAD-等高线草灌纹理": ("绿化", 12),
    "CAD-草坪纹理": ("绿化", 12),
    "CAD-灌木纹理": ("绿化", 16),
    "CAD-水景铺装纹理": ("水体", 12),
}
FILLS = {
    "building": ("建筑", "建筑填色"),
    "hard": ("硬质", "硬质填色"),
    "hard_light": ("浅灰铺装", "浅灰铺装填色"),
    "hard_medium": ("中灰铺装", "中灰铺装填色"),
    "hard_dark": ("深灰铺装", "深灰铺装填色"),
    "runway": ("塑胶", "跑道塑胶填色"),
    "green": ("绿化", "绿化基础填色"),
    "lawn": ("绿化", "草坪填色"),
    "shrub": ("绿化", "灌木填色"),
    "water": ("水体", "水体填色"),
}


class HistoricalInstallerProperties(unittest.TestCase):
    @settings(max_examples=12, deadline=None)
    @given(st.sampled_from(('review', '样本 2', 'café', 'x+y')), st.booleans(), st.booleans())
    @example('样本 2', False, False)
    def test_local_document_links_never_depend_on_an_unlisted_source_file(self, name, listed, duplicate):
        from urllib.parse import quote
        with TemporaryDirectory() as directory:
            package, workspace, manifest = self.fixture(Path(directory))
            asset = package / (name + '.png')
            asset.write_bytes(b'sample')
            guide = package / 'agents/guide.md'
            guide.write_text(f'![sample](../{quote(asset.name)}?v=2#img)\n[remote](https://example.org/a)\n'
                             '[section](#head)\n~~~text\n[demo](future.md)\n~~~\n',encoding='utf8')
            with manifest.open('a',encoding='utf8') as file:
                file.write('agents/guide.md\n'*(1+duplicate))
                if listed:
                    file.write(asset.name+'\n')
            with patch.object(installer,'ROOT',package), patch('builtins.print'):
                if listed and not duplicate:
                    installer.install(workspace,'all')
                    for location in set(installer.TARGETS.values()):
                        self.assertEqual((workspace/location/installer.NAME/asset.name).read_bytes(),b'sample')
                else:
                    with self.assertRaises(ValueError):
                        installer.install(workspace,'all')
                    self.assertFalse(list(workspace.iterdir()))
            self.assertEqual(asset.read_bytes(),b'sample')

    def fixture(self, root: Path) -> tuple[Path, Path, Path]:
        package = root / "package"
        workspace = root / "workspace"
        workspace.mkdir()
        manifest = package / "agents/skill-files.txt"
        manifest.parent.mkdir(parents=True)
        (manifest.parent / "openai.yaml").write_text("test: package", encoding="utf-8")
        (package / "SKILL.md").write_text("# Synthetic skill", encoding="utf-8")
        (root / "outside.txt").write_text("outside", encoding="utf-8")
        manifest.write_text("SKILL.md\nagents/openai.yaml\nagents/skill-files.txt\n", encoding="utf-8")
        return package, workspace, manifest

    @settings(max_examples=30, deadline=None)
    @given(LABEL, st.sampled_from(("parent", "nested_parent", "absolute", "drive", "backslash",
                                   "dot", "repeated_slash", "missing", "directory", "valid")))
    @example("fixture", "parent")
    @example("fixture", "directory")
    @example("有效", "valid")
    def test_only_canonical_existing_package_files_can_be_installed(self, label, kind):
        with TemporaryDirectory() as directory:
            package, workspace, manifest = self.fixture(Path(directory))
            assets = package / "assets"
            assets.mkdir()
            filename = f"sample-{label}.txt"
            (assets / filename).write_text(label, encoding="utf-8")
            entry = {
                "parent": "../outside.txt",
                "nested_parent": "assets/../../outside.txt",
                "absolute": (package.parent / "outside.txt").resolve().as_posix(),
                "drive": f"Q:/{filename}",
                "backslash": f"assets\\{filename}",
                "dot": f"assets/./{filename}",
                "repeated_slash": f"assets//{filename}",
                "missing": f"agents/{filename}",
                "directory": "assets",
                "valid": f"assets/{filename}",
            }[kind]
            with manifest.open("a", encoding="utf-8") as handle:
                handle.write(entry + "\n")
            with patch.object(installer, "ROOT", package), patch("builtins.print"):
                if kind == "valid":
                    installer.install(workspace, "all")
                    for location in set(installer.TARGETS.values()):
                        installed = workspace / location / installer.NAME / entry
                        self.assertEqual(installed.read_text(encoding="utf-8"), label)
                else:
                    exception = FileNotFoundError if kind in {"missing", "directory"} else ValueError
                    with self.assertRaises(exception):
                        installer.install(workspace, "all")
                    self.assertEqual(list(workspace.iterdir()), [])
            self.assertEqual((package.parent / "outside.txt").read_text(encoding="utf-8"), "outside")

    @settings(max_examples=12, deadline=None)
    @given(LABEL, st.integers(0, 2), st.booleans())
    @example("fixture", 0, False)
    @example("fixture", 1, True)
    def test_invalid_second_install_directory_blocks_first_publication(self, label, depth, check_only):
        with TemporaryDirectory() as directory:
            package, workspace, _ = self.fixture(Path(directory))
            destination = Path(installer.TARGETS["claude-code"]) / installer.NAME
            blocked = workspace.joinpath(*destination.parts[:depth + 1])
            blocked.parent.mkdir(parents=True, exist_ok=True)
            blocked.write_text(label, encoding="utf-8")
            first = workspace / ".agents"
            with patch.object(installer, "ROOT", package), patch("builtins.print"):
                if check_only:
                    installer.install(workspace, "codex")
                with self.assertRaises(OSError):
                    installer.install(workspace, "all", check_only)
                self.assertEqual(first.exists(), check_only)
                self.assertEqual(blocked.read_text(encoding="utf-8"), label)


def inspection_tsv(script: Path) -> Path:
    invocation = re.search(r'^\(cpv2-inspect "([^"]+)" ', script.read_text(encoding="utf-8"), re.MULTILINE)
    if invocation is None:
        raise AssertionError(f"Console script is missing its inspection invocation: {script}")
    return Path(invocation[1])


def write_cad_result(tsv: Path, layer: str, extent: int) -> None:
    tsv.write_text(f"FRAME\t0\t0\t{extent}\t{extent + 1}\nLAYER\t{layer}\t0\t1\t4\t4\nEND\t1\t0\n", encoding="utf-8-sig")


def inspect(source: Path, output: Path) -> None:
    call_main(inspection, "--dwg", source, "--output", output)


class HistoricalInspectionProperties(unittest.TestCase):
    @settings(max_examples=20, deadline=None)
    @given(REVISIONS, LABEL, st.integers(2, 1_000),
           st.sampled_from(("silent", "empty", "changed_during_console", "fresh")))
    @example((b"before", b"after"), "closed", 10, "silent")
    @example((b"before", b"after"), "closed", 10, "changed_during_console")
    def test_only_result_for_current_draw_revision_can_be_published(self, payloads, label, extent, mode):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, output = root / "drawing.dwg", root / "manifest.json"
            old_bytes, new_bytes = b"old:" + payloads[0], b"new:" + payloads[1]
            source.write_bytes(old_bytes)
            requests = []
            def first_console(dwg, script, *_):
                self.assertEqual(dwg, source.resolve())
                tsv = inspection_tsv(script)
                requests.append(tsv)
                write_cad_result(tsv, f"old-{label}", 1)

            with patch.object(inspection, "run_accoreconsole", first_console):
                inspect(source, output)
            previous = output.read_bytes()
            previous_tsv = (requests[0].parent / "manifest.tsv").read_bytes()
            self.assertEqual(json.loads(previous)["dwg_sha256"], hashlib.sha256(old_bytes).hexdigest())
            write_cad_result(requests[0], "late-outdated-result", 1)
            source.write_bytes(new_bytes)

            def next_console(dwg, script, *_):
                self.assertEqual(dwg, source.resolve())
                tsv = inspection_tsv(script)
                requests.append(tsv)
                if mode == "empty":
                    tsv.touch()
                if mode in {"changed_during_console", "fresh"}:
                    write_cad_result(tsv, f"new-{label}", extent)
                if mode == "changed_during_console":
                    source.write_bytes(new_bytes + b" concurrent edit")

            with patch.object(inspection, "run_accoreconsole", next_console):
                if mode == "fresh":
                    inspect(source, output)
                else:
                    expected = {
                        "silent": "did not create the inspection manifest",
                        "empty": "did not define a frame",
                        "changed_during_console": "DWG changed during inspection",
                    }[mode]
                    with self.assertRaisesRegex(RuntimeError, expected):
                        inspect(source, output)

            self.assertEqual(len(set(requests)), 2)
            if mode == "fresh":
                data = json.loads(output.read_bytes())
                self.assertEqual(data["dwg_sha256"], hashlib.sha256(new_bytes).hexdigest())
                self.assertEqual(data["frame"], [0, 0, extent, extent + 1])
                self.assertEqual(data["layers"], [f"new-{label}"])
            else:
                self.assertEqual(output.read_bytes(), previous)
                self.assertEqual((requests[0].parent / "manifest.tsv").read_bytes(), previous_tsv)

    @settings(max_examples=9, deadline=None)
    @given(LABEL, st.integers(2, 1_000))
    def test_overlapping_inspections_cannot_bind_another_drawings_layers(self, label, extent):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            first, second = root / "first.dwg", root / "second.dwg"
            first_output, second_output = root / "first.json", root / "second.json"
            first.write_bytes(b"first")
            second.write_bytes(b"second")
            scripts = {}

            def fake_console(dwg, script, *_):
                scripts[dwg] = script
                if dwg == first:
                    with self.assertRaisesRegex(RuntimeError, "did not create the inspection manifest"):
                        inspect(second, second_output)
                else:
                    # Console A reads its script after console B's script has been written.
                    write_cad_result(inspection_tsv(scripts[first]), label, extent)

            with patch.object(inspection, "run_accoreconsole", fake_console):
                inspect(first, first_output)
            self.assertEqual(len(set(scripts.values())), 2)
            self.assertFalse(second_output.exists())
            data = json.loads(first_output.read_bytes())
            self.assertEqual(data["dwg_sha256"], hashlib.sha256(b"first").hexdigest())
            self.assertEqual(data["layers"], [label])


PHOTOSHOP_DOUBLE = """
var vm = require('node:vm');
function simulate(input) {
    var Units = {PIXELS: 1}, DialogModes = {NO: 1}, ElementPlacement = {INSIDE: 1, PLACEATBEGINNING: 2};
    var PurgeTarget = {HISTORYCACHES: 1}, SaveOptions = {DONOTSAVECHANGES: 1};
    function PhotoshopSaveOptions() {}
    function JPEGSaveOptions() {}
    function ActionReference() {}
    ActionReference.prototype.putProperty = ActionReference.prototype.putEnumerated =
        ActionReference.prototype.putIdentifier = function() {};
    function ActionDescriptor() { this.items = {}; }
    ActionDescriptor.prototype.putObject = function(key, type, value) { this.items[key] = value; };
    ActionDescriptor.prototype.putUnitDouble = function(key, type, value) { this.items[key] = value; };
    ActionDescriptor.prototype.putReference = ActionDescriptor.prototype.putInteger =
        ActionDescriptor.prototype.putBoolean = ActionDescriptor.prototype.putDouble =
        ActionDescriptor.prototype.putClass = ActionDescriptor.prototype.putEnumerated = function() {};
    function SolidColor() { this.rgb = {}; }
    function typeId(id) { return id; }
    function art(name) { return {name, typename: 'ArtLayer', visible: false, opacity: 100}; }
    function group(name, layers) {
        return {name, layers, typename: 'LayerSet', layerSets: layers.filter(x => x.typename === 'LayerSet')};
    }
    var fillCalls = [], maskCalls = [], outputCalls = [], fillGroup = null, fill = null, saved = false;
    var current = 0;
    var helper = group('选区辅助', [art('closed')]);
    var groups = [
        helper, group('建筑', []), group('硬质', [group('浅灰铺装', []), group('中灰铺装', []), group('深灰铺装', [])]),
        group('绿化', []), group('塑胶', []), group('水体', [])
    ];
    var textures = input.textures.map(function(name, index) {
        var layer = art(name);
        layer.source = index;
        layer.move = function(dest) {
            if (input.fault === 'placement' && index === 0) throw new Error('CAD texture placement failed');
            this.group = dest.name;
        };
        return layer;
    });
    function executeAction(id, descriptor) {
        if (id === 'Mk  ') {
            maskCalls.push(doc.activeLayer.name);
            if (input.fault === 'mask') throw new Error('Mk layer mask command unavailable');
        }
        var point = descriptor.items['T   '];
        if (point && point.items.Hrzn) current = Math.round(point.items.Hrzn / 50) - 1;
    }
    var doc = {
        layers: groups.concat(textures), layerSets: groups,
        artLayers: {add() {
            fill = art('');
            fill.move = function(dest) { fillGroup = dest.name; dest.layers.push(fill); };
            fill.remove = function() { fill = null; };
            return fill;
        }},
        selection: {
            deselect() {}, expand() {},
            get bounds() {
                return [1, 1, input.accepted[current] ? 10 : 90, 10].map(value => ({value}));
            },
            fill() {
                if (doc.activeLayer !== fill) throw new Error('Fill must target its semantic layer');
                fillCalls.push(current);
            }
        },
        save() { saved = true; },
        saveAs(file) { outputCalls.push(file.fsName); },
        duplicate() {
            return {width: {value: 200}, close() {}, saveAs(file) { outputCalls.push(file.fsName); }};
        }
    };
    var app = {activeDocument: doc, preferences: {}, purge() {}};
    files[input.jobPath] = JSON.stringify(input.job);
    var sandbox = {
        app, Units, DialogModes, ElementPlacement, PurgeTarget, SaveOptions, PhotoshopSaveOptions,
        JPEGSaveOptions, ActionReference, ActionDescriptor, SolidColor, File, executeAction,
        charIDToTypeID: typeId, stringIDToTypeID: typeId
    };
    vm.createContext(sandbox);
    function state() {
        return textures.map(layer => ({name: layer.name, source: layer.source, group: layer.group || null,
                                       opacity: layer.opacity, visible: layer.visible}));
    }
    var error = null, finalizeError = null;
    try { vm.runInContext(input.classify, sandbox); } catch (failure) { error = failure.message; }
    var afterClassify = state();
    if (!error) {
        try { vm.runInContext(input.finalize, sandbox); } catch (failure) { finalizeError = failure.message; }
    }
    return {error, finalizeError, afterClassify, fillCalls, maskCalls, fillGroup, saved, outputCalls,
            fill: fill && fill.name, finalTextures: state(), report: files[input.reportPath]};
}
"""


@unittest.skipUnless(NODE, "offline JSX simulation requires Node.js")
class HistoricalPhotoshopProperties(unittest.TestCase):
    @settings(max_examples=24, deadline=None)
    @given(st.sampled_from(tuple(FILLS)), st.lists(st.booleans(), min_size=1, max_size=12),
           st.sets(st.sampled_from(tuple(TEXTURES))), st.sampled_from(("none", "mask", "placement")))
    @example("green", [True, False], {"CAD-等高线草灌纹理"}, "mask")
    @example("green", [True], {"CAD-等高线草灌纹理", "CAD-草坪纹理", "CAD-灌木纹理"}, "none")
    @example("green", [True], {"CAD-等高线草灌纹理"}, "placement")
    @example("hard_light", [True], {"CAD-铺装排版纹理", "CAD-铺装浅灰纹理"}, "mask")
    @example("shrub", [False], {"CAD-灌木纹理"}, "mask")
    def test_semantic_fill_commits_before_independent_cad_texture_placement(self, class_name, accepted, textures, fault):
        with TemporaryDirectory() as directory, patch("builtins.print"):
            root = Path(directory)
            job_path = root / "job.json"
            classify = root / "apply.jsx"
            finalize = root / "finalize.jsx"
            classification = root / "classification.json"
            job = dict(colors={class_name: "#607080"}, class_reports_dir=str(root), final_psd="/out.psd",
                       preview_jpg="/out.jpg")
            job_path.write_text(json.dumps(job), encoding="utf-8")
            regions = [dict(id=f"region-{index:04d}", seed_600dpi=[50 * (index + 1), 50], bounds_600dpi=[1, 1, 10, 10])
                       for index in range(len(accepted))]
            classification.write_text(json.dumps(dict(classes={class_name: dict(
                helper="closed", regions=regions, bounds_tolerance=0,
                textureLayer="CAD-等高线草灌纹理", textureOpacity=73,
            )})), encoding="utf-8")
            render_js.main(["--template", str(ASSETS / "apply_classification_template.jsx"), "--job", str(job_path),
                            "--output", str(classify), "--classification", str(classification), "--class-name", class_name])
            render_js.main(["--template", str(ASSETS / "finalize_photoshop_template.jsx"), "--job", str(job_path),
                            "--output", str(finalize)])
            names = sorted(textures)
            fixture = dict(job=job, jobPath=job_path.resolve().as_posix(),
                           classify=classify.read_text(encoding="utf-8"), finalize=finalize.read_text(encoding="utf-8"),
                           textures=names, accepted=accepted, fault=fault,
                           reportPath=(root / f"{class_name}.txt").resolve().as_posix())
            actual = run_js(MOCK_FILES + PHOTOSHOP_DOUBLE +
                            "\nconsole.log(JSON.stringify(simulate(" + json.dumps(fixture) + ")));")
        self.assertIsNone(actual["error"])
        self.assertTrue(actual["saved"])
        self.assertEqual(actual["maskCalls"], [])
        self.assertEqual(actual["fillCalls"], [index for index, success in enumerate(accepted) if success])
        self.assertEqual((actual["fillGroup"], actual["fill"]),
                         FILLS[class_name] if any(accepted) or class_name == "shrub" else (None, None))
        self.assertEqual(parse_selection_report(actual["report"], class_name),
                         dict(requested=len(accepted), accepted=sum(accepted),
                              rejected=accepted.count(False), errors=0, complete=True))
        before = [dict(name=name, source=index, group=None, opacity=100, visible=False)
                  for index, name in enumerate(names)]
        self.assertEqual(actual["afterClassify"], before)
        suppressed = set()
        if textures.intersection(("CAD-铺装浅灰纹理", "CAD-铺装中灰纹理", "CAD-铺装深灰纹理")):
            suppressed.add("CAD-铺装排版纹理")
        if textures.intersection(("CAD-草坪纹理", "CAD-灌木纹理")):
            suppressed.add("CAD-等高线草灌纹理")
        if fault == "placement" and names and names[0] not in suppressed:
            self.assertEqual(actual["finalizeError"], "CAD texture placement failed")
            self.assertEqual(actual["outputCalls"], [])
            return

        self.assertIsNone(actual["finalizeError"])
        self.assertEqual(actual["outputCalls"], [job["final_psd"], job["preview_jpg"]])
        expected = []
        for layer in before:
            name = layer["name"]
            group_name, opacity = TEXTURES[name]
            expected.append(layer if name in suppressed else dict(layer, group=group_name, opacity=opacity, visible=True))
        self.assertEqual(actual["finalTextures"], expected)


if __name__ == "__main__":
    unittest.main()
