"""Finite decision tables and concrete failure traces for A1 host boundaries.

All subprocess, CAD and Photoshop operations use temporary inputs or inert
host doubles. These checks constrain the Python/JSX dispatchers and their
observable outputs under the specified host events.
"""
from __future__ import annotations

import hashlib
import io
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from contextlib import redirect_stdout
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
SCRIPTS = ROOT / "scripts"
sys.path[:0] = [str(SCRIPTS), str(ROOT / "workflow_v3")]

import _common
import confirm_layer_plan
import filter_master_pdf
import inspect_dwg
import install_skill
import plot_hard_material_pdfs
import plot_master_pdf
from render_js import load_template
import run_photoshop_pipeline as ps
import run_pipeline
from workflow import safe_name
from cad_fixture import file_answer, native_pdf


def main(module, *args):
    with patch.object(sys, "argv", [module.__name__, *map(str, args)]), redirect_stdout(io.StringIO()):
        return module.main()


def write_json(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")


def read_json(path):
    return json.loads(path.read_bytes())


def inspect_path(script):
    invocation = re.search(r'^\(cpv2-inspect "([^"]+)" ', script.read_text("utf-8"), re.M)
    if invocation is None:
        raise AssertionError("No inspection output argument")
    return Path(invocation[1])


def write_cad_tsv(path, layer):
    path.write_text(f"FRAME\t1\t2\t101\t62\nLAYER\t{layer}\t0\t1\t1\t1\nEND\t1\t0\n", encoding="utf-8")


class CadHostProofs(unittest.TestCase):
    def test_trust_preserves_prior_entries_and_silence_cannot_publish(self):
        with TemporaryDirectory() as td:
            root = Path(td).resolve()
            source, out = root / "source.dwg", root / "out.json"
            source.write_bytes(b"synthetic")
            requests = []
            for prior_paths, produces in itertools.product(("", "C:/Trusted;D:/Shared"), (False, True)):
                with self.subTest(prior=prior_paths, fresh=produces):
                    def console(dwg, script, *_):
                        self.assertEqual(dwg, source)
                        lines = script.read_text("utf-8").splitlines()
                        trust = [line for line in lines if "TRUSTEDPATHS" in line]
                        self.assertEqual(len(trust), 3)
                        self.assertEqual(trust[0], '(setq cpv2-prior-trust (getvar "TRUSTEDPATHS"))')
                        self.assertEqual(trust[2], '(setvar "TRUSTEDPATHS" cpv2-prior-trust)')
                        capture = re.fullmatch(
                            r'\(setvar "TRUSTEDPATHS" \(strcat \(getvar "TRUSTEDPATHS"\) "([^"]+)"\)\)',
                            trust[1],
                        )
                        self.assertIsNotNone(capture)
                        self.assertEqual((prior_paths + capture[1]).split(";"),
                                         prior_paths.split(";") + [SCRIPTS.as_posix()])
                        expected_load = f'(load "{(SCRIPTS / "inspect_dwg.lsp").as_posix()}")'
                        self.assertEqual([line for line in lines if line.startswith("(load ")], [expected_load])
                        self.assertLess(lines.index(trust[1]), lines.index(expected_load))
                        self.assertLess(lines.index(expected_load),lines.index(trust[2]))
                        self.assertNotIn("SECURELOAD", "\n".join(lines))
                        tsv = inspect_path(script)
                        requests.append(tsv)
                        if produces:
                            write_cad_tsv(tsv, "fresh")

                    out.unlink(missing_ok=True)
                    with patch.object(inspect_dwg, "run_accoreconsole", console):
                        if produces:
                            main(inspect_dwg, "--dwg", source, "--output", out)
                            self.assertEqual(read_json(out)["layers"], ["fresh"])
                        else:
                            with self.assertRaisesRegex(RuntimeError, "did not create the inspection manifest"):
                                main(inspect_dwg, "--dwg", source, "--output", out)
                            self.assertFalse(out.exists())
            self.assertEqual(len(set(requests)), 4)

    def test_copy_isolates_host_write_through_normal_failure_and_timeout(self):
        for outcome in ("success", "error", "timeout"):
            with self.subTest(outcome=outcome), TemporaryDirectory() as td:
                root = Path(td).resolve()
                source, script = root / "original.dwg", root / "job.scr"
                source.write_bytes(b"sealed revision")
                neighbor = root / "original.bak"
                neighbor.write_bytes(b"existing backup")
                script.touch()
                calls = []

                def console(argv, **kwargs):
                    calls.append(argv)
                    current = Path(argv[argv.index("/i") + 1])
                    self.assertEqual(current.read_bytes(), b"sealed revision")
                    self.assertEqual(current.parent, root)
                    current.write_bytes(b"simulated host changed drawing")
                    current.with_suffix(".bak").write_bytes(b"temporary backup")
                    if outcome == "timeout":
                        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
                    return subprocess.CompletedProcess(argv, int(outcome == "error"), b"result", b"")

                with patch.object(_common, "accoreconsole_path", return_value="fake-console"), \
                        patch.object(_common.subprocess, "run", console):
                    if outcome == "success":
                        _common.run_accoreconsole(source, script, None, 2)
                    else:
                        failure = subprocess.TimeoutExpired if outcome == "timeout" else RuntimeError
                        with self.assertRaises(failure):
                            _common.run_accoreconsole(source, script, None, 2)
                self.assertEqual(len(calls), 1)
                self.assertEqual(source.read_bytes(), b"sealed revision")
                self.assertEqual(neighbor.read_bytes(), b"existing backup")
                self.assertEqual(set(root.glob("*.dwg")), {source})
                self.assertEqual(set(root.glob("*.bak")), {neighbor})

    def test_optional_layer_requires_a_typed_zero_and_registered_frame(self):
        pdf_api = _common.load_pikepdf()
        evidence = {
            "explicit-zero": 0, "positive": 1, "negative": -1, "boolean": False,
            "real": 0.0, "string": "0", "unknown": None, "missing-record": None,
            "missing-count": None,
        }
        # Explicit publication oracle for the OCG availability × CAD evidence table.
        for frame, requested, companion, count in itertools.product(
            (False, True), (False, True), (False, True), evidence
        ):
            with self.subTest(frame=frame, requested=requested, companion=companion, count=count), TemporaryDirectory() as td:
                root = Path(td)
                master, resolved, inspection, output = (root / name for name in ("master.pdf", "roles", "inspection", "out"))
                groups = ["noise"] + (["F"] if frame else []) + (["R"] if requested else []) + (["S"] if companion else [])
                with pdf_api.Pdf.new() as pdf:
                    pdf.add_blank_page()
                    pdf.Root.OCProperties = pdf_api.Dictionary(
                        OCGs=[pdf.make_indirect(pdf_api.Dictionary(Name=group)) for group in groups]
                    )
                    pdf.save(master)
                details = [{"name": "F", "frame_entity_count": 0}]
                if count != "missing-record":
                    detail = {"name": "R"}
                    if count != "missing-count":
                        detail["frame_entity_count"] = evidence[count]
                    details.append(detail)
                write_json(inspection, {"layer_details": details})
                write_json(resolved, {"roles": {"overlay": ["R"] + (["S"] if companion else [])}})
                args = ("--master", master, "--resolved-layers", resolved, "--manifest", inspection,
                        "--output-dir", output, "--frame-layer", "F")
                if not frame or (not requested and count != "explicit-zero"):
                    with self.assertRaisesRegex(RuntimeError, "possible frame content"):
                        main(filter_master_pdf, *args)
                    self.assertEqual(list(output.iterdir()), [])
                    continue
                main(filter_master_pdf, *args)
                catalog = read_json(output / "semantic-pdfs.json")
                skipped = read_json(output / "skipped-semantic-layers.json")
                self.assertEqual(set(catalog), {"overlay"} if requested or companion else set())
                self.assertEqual(set(skipped), set() if catalog else {"overlay"})
                record = (catalog or skipped)["overlay"]
                self.assertEqual(record["omitted_layers"], [] if requested else ["R"])
                if catalog:
                    with pdf_api.open(record["pdf"]) as result:
                        config = result.Root.OCProperties.D
                        self.assertEqual([str(group.Name) for group in config.ON], groups[1:])
                        self.assertEqual([str(group.Name) for group in config.OFF], ["noise"])

    def test_cad_plot_protocol_uses_thin_strokes_in_every_default_native_entry(self):
        with TemporaryDirectory() as td:
            root = Path(td).resolve()
            source, manifest, hard = (root / name for name in ("source.dwg", "drawing.json", "materials.json"))
            source.write_bytes(b"synthetic")
            write_json(hard, {"source_layer": "H", "materials": {
                name: {"styles": [f"pattern-{name}"]} for name in ("light", "medium", "dark")
            }})
            prompts = ("command", "details", "layout", "device", "media", "units", "orientation",
                       "upside_down", "area", "lower", "upper", "scale", "offset", "style_enabled",
                       "style", "lineweights", "shade", "path", "save_setup", "proceed")
            traces = []

            def console(dwg, script, *_):
                script.with_suffix('.console.log').write_text('CADPS_PREPARED\nCADPS_HATCH_ISOLATED\n')
                lines = script.read_text("utf-8").splitlines()
                first = lines.index("_.-PLOT")
                prompt_args = dict(zip(prompts, lines[first:first + len(prompts)], strict=True))
                Path(file_answer(prompt_args["path"])).write_bytes(native_pdf(('F','H')))
                isolation = [line for line in lines if line.startswith("(cpv2-isolate-hatch-styles ")]
                traces.append((prompt_args, isolation))

            with patch.object(plot_master_pdf, "run_accoreconsole", console):
                for width, height, orientation in ((40, 90, "P"), (60, 60, "L"), (90, 40, "L")):
                    traces.clear()
                    write_json(manifest, dict(dwg=str(source), frame_layer="F", frame=[1, 2, 1 + width, 2 + height]))
                    master_args = ("--manifest", manifest, "--output", root / f"master-{width}.pdf")
                    main(plot_master_pdf, *master_args)
                    main(plot_hard_material_pdfs, "--manifest", manifest, "--hard-material-manifest", hard,
                         "--output-dir", root / f"hatch-{width}")
                    main(plot_master_pdf, "--manifest", manifest, "--output", root / f"wide-{width}.pdf",
                         "--plot-lineweights")
                    self.assertEqual(len(traces), 5)
                    for i, (answers, isolation) in enumerate(traces):
                        with self.subTest(width=width, height=height, entry=i):
                            self.assertEqual((answers["area"], answers["lower"], answers["upper"], answers["orientation"]),
                                             ("W", "1,2", f"{1 + width},{2 + height}", orientation))
                            self.assertEqual(answers["lineweights"], ("N", "N", "N", "N", "Y")[i])
                            self.assertEqual(len(isolation), int(0 < i < 4))
                            if isolation:
                                self.assertIn(("pattern-light", "pattern-medium", "pattern-dark")[i - 1], isolation[0])

    def test_lisp_acceptance_distinguishes_line_endings_integrity_and_bundle_location(self):
        contents = (SCRIPTS / "inspect_dwg.lsp").read_bytes().replace(b"\r\n", b"\n")
        with TemporaryDirectory() as td:
            root = Path(td).resolve()
            bundle = root / "canonical bundle"
            bundle.mkdir()
            helper = bundle / "inspect_dwg.lsp"
            alias = root / "alias"
            alias.mkdir()
            for directory in (bundle, alias / ".." / bundle.name):
                for state in ("missing", "LF", "CRLF", "edited"):
                    with self.subTest(canonical=directory == bundle, state=state):
                        helper.unlink(missing_ok=True)
                        if state != "missing":
                            payload = {
                                "LF": contents, "CRLF": contents.replace(b"\n", b"\r\n"),
                                "edited": contents + b"\n; inert verification fixture\n",
                            }[state]
                            helper.write_bytes(payload)
                        with patch.object(_common, "LISP_DIRECTORY", directory):
                            if directory == bundle and state in {"LF", "CRLF"}:
                                _, before, load, _ = _common.bundled_lisp_commands(helper.name)
                                self.assertIn(directory.as_posix(), before)
                                self.assertEqual(load, f'(load "{helper.as_posix()}")')
                                with self.assertRaisesRegex(ValueError, "Unknown bundled AutoLISP helper"):
                                    _common.bundled_lisp_commands("unlisted.lsp")
                            else:
                                with self.assertRaises(RuntimeError):
                                    _common.bundled_lisp_commands(helper.name)
            self.assertEqual(_common.lisp_string('材"\\', "label"), '"材\\"\\\\"')

    def test_plot_is_reachable_only_after_explicit_and_successful_confirmation(self):
        for flag, plan, confirmed in itertools.product((False, True), repeat=3):
            with self.subTest(flag=flag, plan=plan, confirmed=confirmed), TemporaryDirectory() as td:
                root = Path(td)
                approved_plan = root / "approval.json"
                if plan:
                    approved_plan.touch()
                trace = []

                class ValidatorRejected(RuntimeError):
                    pass

                class PlotReached(RuntimeError):
                    pass

                def run(script, *args):
                    name = Path(script).stem
                    trace.append(name)
                    if name == "inspect_dwg":
                        write_json(root / "dwg-manifest.json", {"dwg_sha256": "test-revision"})
                    if name == "confirm_layer_plan" and not confirmed:
                        raise ValidatorRejected()
                    if name == "plot_master_pdf":
                        self.assertEqual(args[-2:], ("--expected-dwg-sha256", "test-revision"))
                        raise PlotReached()

                args = ["--dwg", "dummy.dwg", "--output-dir", root, "--layer-plan", approved_plan,
                        "--execute-photoshop"]
                if flag:
                    args.append("--confirm-layer-plan")
                expected = [
                    ("create_layer_plan",) if not flag else (),
                    ("confirm_layer_plan",) if flag and plan else (),
                    ("plot_master_pdf",) if flag and plan and confirmed else (),
                ]
                failure = (PlotReached if flag and plan and confirmed else
                           ValidatorRejected if flag and plan else SystemExit)
                with patch.object(run_pipeline, "run", run), self.assertRaises(failure):
                    main(run_pipeline, *args)
                self.assertEqual(trace, ["inspect_dwg", "resolve_layers", *itertools.chain.from_iterable(expected)])

    def test_confirmation_binds_three_revision_records_and_all_mandatory_roles(self):
        roles = ("select_all", "select_building", "select_hard", "select_green")
        first = hashlib.sha256(b"first drawing").hexdigest()
        second = hashlib.sha256(b"second drawing").hexdigest()
        with TemporaryDirectory() as td:
            root = Path(td)
            dwg, manifest, resolved, plan, output = (root / n for n in ("source", "manifest", "roles", "plan", "decision"))
            write_json(resolved, {"roles": {role: ["A"] for role in roles}})
            args = ("--manifest", manifest, "--resolved-layers", resolved, "--layer-plan", plan, "--output", output)
            states = [("all", "enabled"),
                      *((role, mutation) for role in roles for mutation in ("absent", "disabled", "empty"))]
            for source_rev, inspected_rev, approved_rev in itertools.product((first, second), repeat=3):
                dwg.write_bytes(b"first drawing" if source_rev == first else b"second drawing")
                write_json(manifest, dict(dwg=str(dwg), dwg_sha256=inspected_rev, frame_layer="F", layers=["A", "F"]))
                for key, state in states:
                    with self.subTest(source=source_rev == first, inspected=inspected_rev == first,
                                      approved=approved_rev == first, role=key, state=state):
                        output.unlink(missing_ok=True)
                        exports = [
                            dict(role=role, enabled=not (role == key and state == "disabled"),
                                 layers=[] if role == key and state == "empty" else ["A"])
                            for role in roles if not (role == key and state == "absent")
                        ]
                        write_json(plan, dict(status="confirmed", dwg=str(dwg), dwg_sha256=approved_rev,
                                              frame_layer="F", base_lineart={"layers": ["A"]}, individual_exports=exports))
                        if len({source_rev, inspected_rev, approved_rev}) == 1 and key == "all":
                            main(confirm_layer_plan, *args)
                            self.assertEqual(read_json(output)["dwg_sha256"], source_rev)
                            self.assertEqual(set(read_json(output)["roles"]), {*roles, "base_lineart"})
                        else:
                            with self.assertRaises(SystemExit):
                                main(confirm_layer_plan, *args)
                            self.assertFalse(output.exists())

    def test_interleaved_inspection_ignores_stale_and_rejects_midrun_edit(self):
        with TemporaryDirectory() as td:
            root = Path(td).resolve()
            a, b = root / "first.dwg", root / "second.dwg"
            a.write_bytes(b"first stable")
            b.write_bytes(b"second before")
            a_output, b_output = root / "first.json", root / "second.json"
            b_output.write_bytes(b"earlier published evidence")
            cache = root / ".cad-inspect"
            cache.mkdir()
            write_cad_tsv(cache / "manifest.tsv", "stale")
            requests = {}

            def console(dwg, script, *_):
                tsv = inspect_path(script)
                requests[dwg] = tsv
                if dwg == a:
                    with self.assertRaisesRegex(RuntimeError, "did not create the inspection manifest"):
                        main(inspect_dwg, "--dwg", b, "--output", b_output)
                else:
                    write_cad_tsv(requests[a], "A-only")

            with patch.object(inspect_dwg, "run_accoreconsole", console):
                main(inspect_dwg, "--dwg", a, "--output", a_output)
            self.assertEqual(len(set(requests.values())), 2)
            self.assertEqual(read_json(a_output)["layers"], ["A-only"])
            self.assertEqual(b_output.read_bytes(), b"earlier published evidence")

            def edited(dwg, script, *_):
                write_cad_tsv(inspect_path(script), "B-before")
                dwg.write_bytes(b"second edited")

            with patch.object(inspect_dwg, "run_accoreconsole", edited):
                with self.assertRaisesRegex(RuntimeError, "changed during inspection"):
                    main(inspect_dwg, "--dwg", b, "--output", b_output)
            self.assertEqual(b_output.read_bytes(), b"earlier published evidence")
            self.assertIn("A-only", (cache / "manifest.tsv").read_text("utf-8"))

    def test_pdf_must_be_produced_in_this_invocation(self):
        # A deterministic PDF may have the same timestamp or content, but
        # touching the previous destination is insufficient.
        cases = {
            "silent-absent": (False, None, False, False),
            "silent-existing": (True, None, False, False),
            "deleted": (True, "delete", False, False),
            "empty-new": (False, b"", True, False),
            "empty-after-old": (True, b"", True, False),
            "written-with-same-mtime": (True, b"other payload", False, True),
            "fresh-new": (False, b"first payload", True, True),
            "fresh-overwrite": (True, b"new payload", True, True),
            "timestamp-only": (True, "touch", True, False),
            "same-content": (True, b"old payload", True, True),
        }
        old_ns, new_ns = 1_700_000_000_000_000_000, 1_700_000_020_000_000_000
        for label, (previous, operation, new_time, accepted) in cases.items():
            with self.subTest(case=label), TemporaryDirectory() as td:
                if isinstance(operation, bytes) and operation:
                    operation = native_pdf(label=operation)
                root = Path(td)
                target = root / "plot.pdf"
                if previous:
                    target.write_bytes(native_pdf(label=b"old payload"))
                    os.utime(target, ns=(old_ns, old_ns))

                def console(dwg,script,*_):
                    script.with_suffix('.console.log').write_text('CADPS_PREPARED\n')
                    lines = script.read_text('utf-8-sig').splitlines()
                    temp = Path(file_answer(lines[lines.index('_.-PLOT')+17]))
                    self.assertFalse(temp.exists())
                    self.assertNotEqual(temp,target)
                    if operation == "delete":
                        temp.write_bytes(b"discard")
                        temp.unlink()
                    elif operation == "touch":
                        os.utime(target, ns=(new_ns,new_ns))
                    elif operation is not None:
                        temp.write_bytes(operation)
                        stamp = new_ns if new_time else old_ns
                        os.utime(temp, ns=(stamp, stamp))

                args = SimpleNamespace(device="plotter", plot_style="mono.ctb", accoreconsole=None, timeout=1)
                manifest = {"dwg": str(root / "mock.dwg"), "frame": [0, 0, 50, 30]}
                with patch.object(plot_master_pdf, "run_accoreconsole", console):
                    if accepted:
                        self.assertEqual(plot_master_pdf.plot_pdf(manifest, target, args)[1], "L")
                        self.assertEqual(target.read_bytes(), operation)
                    else:
                        with self.assertRaisesRegex(RuntimeError, "did not create a fresh PDF"):
                            plot_master_pdf.plot_pdf(manifest, target, args)
                        self.assertEqual(target.read_bytes() if target.exists() else None,
                                         native_pdf(label=b'old payload') if previous else None)


PS_CLASSES = ("building", "hard_light", "hard_medium", "hard_dark", "hard",
              "runway", "lawn", "shrub", "water")
PS_IMPORTS = ("building_first_floor", "texture_hard", "texture_runway", "texture_green",
              "texture_water", "magic_wand_helper")


def selection_report(name, outcome="accepted"):
    return (f"class={name}\nrequested=1\nregion-0000={outcome};fixture\n"
            f"accepted={int(outcome == 'accepted')}\nrejected=0\n"
            f"errors={int(outcome == 'error')}\ncompleted=true\n")


class PhotoshopRunnerProofs(unittest.TestCase):
    def test_transport_timeout_does_not_repeat_and_handles_current_markers(self):
        for baseline, result in itertools.product((False, True), ("ok", "fatal", "late", "missing")):
            with self.subTest(old_marker=baseline, result=result), TemporaryDirectory() as td:
                root = Path(td)
                marker = root / "marker"
                if baseline:
                    marker.write_text("fatal=old invocation", encoding="utf-8")
                trace = []

                def execute(script, *, timeout):
                    self.assertEqual(timeout, 90)
                    self.assertFalse(marker.exists())
                    trace.append(script.name)
                    if result in {"ok", "fatal"}:
                        marker.write_text("ok=true" if result == "ok" else "fatal=render", encoding="utf-8")
                    raise TimeoutError("simulated transport timeout")

                def waiter(path, _started, budget):
                    self.assertEqual((path, budget), (marker, 17))
                    trace.append("wait")
                    if result == "late":
                        path.write_text("ok=true", encoding="utf-8")
                    else:
                        raise TimeoutError("simulated host produced no marker")

                args = (SimpleNamespace(execute=execute), root / "job.jsx", marker, 17)
                with patch.object(ps, "wait_for", waiter):
                    if result == "fatal":
                        with self.assertRaisesRegex(RuntimeError, "render"):
                            ps.submit(*args)
                    elif result == "missing":
                        with self.assertRaisesRegex(TimeoutError, "no marker"):
                            ps.submit(*args)
                    else:
                        ps.submit(*args)
                self.assertEqual(trace, ["job.jsx"] + (["wait"] if result in {"late", "missing"} else []))

    def test_finalize_report_gate_covers_each_required_class_before_open(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            job_path = root / "job.json"
            resume, preview = root / "resumed.marker", root / "final.jpg"
            write_json(job_path, dict(class_reports_dir=str(root), workspace_open_done=str(resume),
                                      preview_jpg=str(preview), final_psd=str(root / "final.psd")))
            epoch = 1_700_000_000
            os.utime(job_path, (epoch + 10, epoch + 10))
            for name in PS_CLASSES:
                script = root / f"photoshop-apply-{name}.jsx"
                script.touch()
                script_time = epoch + (5 if name == "building" else 20)
                os.utime(script, (script_time, script_time))
                report = root / f"{name}.txt"
                report.write_text(selection_report(name), encoding="utf-8")
                os.utime(report, (epoch + 30, epoch + 30))

            def run():
                main(ps, "--job", job_path, "--output-dir", root, "--resume-finalize", "--step-timeout", "1")

            for name, failure in itertools.product(PS_CLASSES, ("missing", "stale", "partial", "error")):
                with self.subTest(class_name=name, failure=failure):
                    report = root / f"{name}.txt"
                    if failure == "missing":
                        report.unlink()
                    else:
                        content = selection_report(name, "error" if failure == "error" else "accepted")
                        report.write_text(content.replace("completed=true", "") if failure == "partial"
                                          else content, encoding="utf-8")
                        stamp = epoch + (7 if name == "building" else 15) if failure == "stale" else epoch + 30
                        os.utime(report, (stamp, stamp))
                    with patch.object(ps, "PhotoshopMcpSession") as host:
                        with self.assertRaisesRegex(RuntimeError, name):
                            run()
                        host.assert_not_called()
                    report.write_text(selection_report(name), encoding="utf-8")
                    os.utime(report, (epoch + 30, epoch + 30))

            trace = []

            def execute(script, *, timeout):
                trace.append(script.name)
                if script.name == "photoshop-resume-workspace.jsx":
                    resume.write_text("ok=true", encoding="utf-8")
                if script.name == "photoshop-finalize.jsx":
                    preview.write_bytes(b"simulated fresh output")
                    raise TimeoutError("transport timeout after output")
                return {"isError": False}

            with patch.object(ps, "PhotoshopMcpSession") as host, patch.object(ps, "wait_for") as wait:
                host.return_value.__enter__.return_value.execute.side_effect = execute
                run()
                wait.assert_not_called()
            self.assertEqual(trace, ["check_workspace.jsx", "photoshop-resume-workspace.jsx", "photoshop-finalize.jsx"])

    def test_optional_import_plan_matches_each_subset_and_validates_before_host(self):
        optionals = PS_IMPORTS[:-1]
        for states in itertools.product(("absent", "null", "file"), repeat=len(optionals)):
            with self.subTest(states=states):
                pdfs = {role: f"/{role}.pdf" if state == "file" else None
                        for role, state in reversed(tuple(zip(optionals, states))) if state != "absent"}
                desired = tuple(itertools.compress(optionals, [state == "file" for state in states]))
                self.assertEqual(ps.workspace_roles({"pdfs": pdfs, "magic_wand_helper": "/helper.pdf"}),
                                 (*desired, "magic_wand_helper"))

        with TemporaryDirectory() as td:
            root = Path(td)
            job = root / "job.json"
            for role, bad_value in itertools.product(PS_IMPORTS, (False, {}, "   ")):
                with self.subTest(role=role, value=bad_value):
                    content = {"pdfs": {}, "magic_wand_helper": "/helper.pdf", "class_reports_dir": str(root)}
                    if role == "magic_wand_helper":
                        content[role] = bad_value
                    else:
                        content["pdfs"][role] = bad_value
                    write_json(job, content)
                    with patch.object(ps, "PhotoshopMcpSession") as host, self.assertRaisesRegex(ValueError, role):
                        main(ps, "--job", job, "--output-dir", root)
                    host.assert_not_called()
            for count in (0, 2, 5):
                available = optionals[:count]
                write_json(job, dict(pdfs={role: f"/{role}.pdf" for role in reversed(available)},
                                     magic_wand_helper="/helper.pdf", class_reports_dir=str(root),
                                     workspace_open_done=str(root / "open.done"),
                                     preview_jpg=str(root / "preview.jpg"), final_psd=str(root / "final.psd")))
                trace = []

                def submit(_host, script, marker, _timeout):
                    trace.append(script.stem)
                    if marker.suffix == ".txt":
                        marker.write_text(selection_report(marker.stem), encoding="utf-8")

                with patch.object(ps, "PhotoshopMcpSession"), patch.object(ps, "submit", submit):
                    main(ps, "--job", job, "--output-dir", root)
                self.assertEqual(trace, [
                    "photoshop-open-workspace", *(f"photoshop-import-{role}" for role in available),
                    "photoshop-import-magic_wand_helper", *(f"photoshop-apply-{name}" for name in PS_CLASSES),
                    "photoshop-finalize",
                ])


NODE = shutil.which("node")


def evaluate_js(harness, payload):
    program = "var input = " + json.dumps(payload) + ";\n" + harness
    proc = subprocess.run([NODE, "-"], input=program, encoding="utf-8",
                          capture_output=True, timeout=25)
    if proc.returncode:
        raise AssertionError(proc.stderr)
    return json.loads(proc.stdout)


def render_fixture(template, **arguments):
    import render_js

    with TemporaryDirectory() as td, redirect_stdout(io.StringIO()):
        root = Path(td)
        job = root / "job.json"
        script = root / "step.jsx"
        write_json(job, arguments.pop("job"))
        args = ["--template", str(ASSETS / f"{template}_template.jsx"),
                "--job", str(job), "--output", str(script)]
        if "classification" in arguments:
            classification = root / "classification.json"
            write_json(classification, arguments["classification"])
            args.extend(["--classification", str(classification), "--class-name", arguments["class_name"]])
        render_js.main(args)
        return script.read_text("utf-8"), job.resolve().as_posix()


@unittest.skipUnless(NODE, "offline JSX action verifier requires Node.js")
class PhotoshopActionProofs(unittest.TestCase):
    def test_solid_texture_overlays_stay_under_the_declared_layer_opacity(self):
        from test_a1_properties import MOCK_FILES
        from test_historical_properties import PHOTOSHOP_DOUBLE

        roles = (
            ("CAD-铺装排版纹理", "硬质", 13),
            ("CAD-铺装浅灰纹理", "浅灰铺装", 24),
            ("CAD-铺装中灰纹理", "中灰铺装", 24),
            ("CAD-铺装深灰纹理", "深灰铺装", 24),
            ("CAD-跑道图案纹理", "塑胶", 14),
            ("CAD-等高线草灌纹理", "绿化", 12),
            ("CAD-草坪纹理", "绿化", 12),
            ("CAD-灌木纹理", "绿化", 16),
            ("CAD-水景铺装纹理", "水体", 12),
        )
        job = dict(colors={"water": "#607080"}, class_reports_dir="/reports",
                   final_psd="/final.psd", preview_jpg="/preview.jpg")
        cases = [list(itertools.compress(range(len(roles)), combination))
                 for combination in itertools.product((False, True), repeat=len(roles))]
        classify, _ = render_fixture("apply_classification", job=job, class_name="water",
                                     classification={"classes": {"water": {
                                         "helper": "closed", "regions": [], "bounds_tolerance": 0}}})
        finalize, job_path = render_fixture("finalize_photoshop", job=job)
        traces = evaluate_js(MOCK_FILES + PHOTOSHOP_DOUBLE + """
            console.log(JSON.stringify(input.cases.map(textures => {
                const result = simulate(Object.assign({}, input.fixture, {textures}));
                return [result.error, result.finalizeError, result.afterClassify, result.finalTextures];
            })));
        """, dict(cases=[[roles[index][0] for index in present] for present in cases],
                  fixture=dict(classify=classify, finalize=finalize, job=job, jobPath=job_path,
                               accepted=[], fault="none", reportPath=Path("/reports/water.txt").resolve().as_posix())))
        for present, (error, final_error, before, after) in zip(cases, traces, strict=True):
            with self.subTest(overlays=present):
                self.assertEqual((error, final_error), (None, None))
                self.assertEqual(len(before), len(present))
                self.assertEqual(len(after), len(present))
                for index, initial, final in zip(present, before, after, strict=True):
                    name, group, opacity = roles[index]
                    blocked = ((index == 0 and bool({1, 2, 3}.intersection(present))) or
                               (index == 5 and bool({6, 7}.intersection(present))))
                    self.assertEqual((initial["name"], initial["group"], initial["visible"]), (name, None, False))
                    self.assertEqual((final["name"], final["source"]), (name, initial["source"]))
                    if blocked:
                        self.assertEqual(final, initial)
                    else:
                        self.assertEqual((final["group"], final["visible"], final["opacity"]), (group, True, opacity))
                        # For one fully black overlay on unit white, ordinary alpha
                        # blending retains the stated white fraction at each pixel.
                        self.assertGreaterEqual(100 - final["opacity"], 76)

    def test_style_copy_preserves_pointwise_target_geometry(self):
        from test_a1_properties import MOCK_FILES

        job = dict(reference_psd="/reference.psd", workspace_psd="/work.psd", final_psd="/final.psd",
                   style_report="/status", style_done="/done", reference_styles={"Terrain": "Ref/Candidate"},
                   document_name="Territory")
        script, job_path = render_fixture("apply_reference_styles", job=job)
        result = evaluate_js(MOCK_FILES + """
            var vm = require('node:vm');
            files[input.jobPath] = JSON.stringify(input.job);
            var calls = [], clipboard;
            function layer(name, pixels, mask, origin, fx) {
                return {name, typename:'ArtLayer', pixels, mask, origin, fx,
                    duplicate() { throw new Error('unexpected transfer of layer'); },
                    move(group) { group.layers.push(this); }};
            }
            function group(name, layers) { return {name, typename:'LayerSet', layers}; }
            var referenceShape = layer('Candidate', [1,0,0,0], [1,0,0,0], [99,100], 'pattern');
            var targetShape = layer('Terrain', [0,1,1,0], [0,1,0,0], [2,8], 'plain');
            var reference = {id:1, fullName:new File('/reference.psd'), layers:[group('Ref', [referenceShape])]};
            var target = {id:2, name:'Territory', fullName:new File('/work.psd'), layers:[targetShape],
                layerSets:{add() { var g = group('', []); target.layers.push(g); return g; }},
                artLayers:{add() { return layer('', [0,0,0,0], null, [0,0], null); }}};
            var app = {documents:[target, reference]};
            function executeAction(id) {
                var current = app.activeDocument.activeLayer;
                calls.push([id, current.name]);
                if (id === 'CpFX') clipboard = current.fx;
                else if (id === 'PaFX') current.fx = clipboard;
                else throw new Error('unmodeled action ' + id);
            }
            var sandbox = {app, File, DialogModes:{NO:1}, ElementPlacement:{INSIDE:1},
                           charIDToTypeID:id => id, executeAction};
            vm.runInNewContext(input.script, sandbox);
            var library = target.layers[1];
            console.log(JSON.stringify([calls, referenceShape, targetShape, library, files['/done']]));
        """, dict(script=script, job=job, jobPath=job_path))
        actions, ref, actual, library, done = result
        self.assertEqual(actions, [
            ["CpFX", "Candidate"], ["PaFX", "Terrain"],
            ["CpFX", "Candidate"], ["PaFX", "样式-Terrain-来自-Ref_Candidate"],
        ])
        self.assertEqual((ref["pixels"], ref["mask"], ref["origin"]), ([1, 0, 0, 0], [1, 0, 0, 0], [99, 100]))
        self.assertEqual((actual["pixels"], actual["mask"], actual["origin"], actual["fx"]),
                         ([0, 1, 1, 0], [0, 1, 0, 0], [2, 8], "pattern"))
        template, = library["layers"]
        self.assertEqual((template["pixels"], template["mask"], template["fx"]), ([0, 0, 0, 0], None, "pattern"))
        self.assertFalse(library["visible"])
        self.assertEqual(done, "ok=true\ncount=1")

    def test_mask_unavailable_and_later_placement_failure_leave_prior_fill_saved(self):
        from test_a1_properties import MOCK_FILES
        from test_historical_properties import PHOTOSHOP_DOUBLE
        from summarize_selection_reports import parse_selection_report

        job = dict(colors={"water": "#607080"}, class_reports_dir="/reports",
                   final_psd="/final.psd", preview_jpg="/preview.jpg")
        areas = [dict(id=f"region-{index:04d}", seed_600dpi=[50 * (index + 1), 50], bounds_600dpi=[1, 1, 10, 10])
                 for index in range(2)]
        classify, _ = render_fixture("apply_classification", job=job, class_name="water",
                                     classification={"classes": {"water": {
                                         "helper": "closed", "regions": areas, "bounds_tolerance": 0,
                                         "textureLayer": "CAD-水景铺装纹理", "textureOpacity": 100}}})
        finalize, job_path = render_fixture("finalize_photoshop", job=job)
        results = evaluate_js(MOCK_FILES + PHOTOSHOP_DOUBLE + """
            console.log(JSON.stringify(['none','mask','placement'].map(fault =>
                simulate(Object.assign({}, input, {fault})))));
        """, dict(classify=classify, finalize=finalize, job=job, jobPath=job_path,
                  reportPath=Path("/reports/water.txt").resolve().as_posix(), accepted=[True, False],
                  textures=["CAD-水景铺装纹理", "CAD-铺装排版纹理"]))
        normal, mask, partial = results
        self.assertEqual(mask, normal)
        self.assertTrue(partial["saved"])
        self.assertEqual((partial["error"], partial["fillCalls"], partial["maskCalls"]), (None, [0], []))
        self.assertEqual(partial["afterClassify"], normal["afterClassify"])
        self.assertEqual(parse_selection_report(partial["report"], "water"),
                         {"requested": 2, "accepted": 1, "rejected": 1, "errors": 0, "complete": True})
        self.assertEqual(partial["finalizeError"], "CAD texture placement failed")
        self.assertEqual(partial["outputCalls"], [])
        self.assertEqual(partial["finalTextures"][1]["group"], "硬质")
        self.assertEqual(normal["outputCalls"], ["/final.psd", "/preview.jpg"])

    def test_style_resolution_is_unique_within_a_rank_and_order_invariant(self):
        script = load_template(ASSETS / "apply_reference_styles_template.jsx")
        functions = script[script.index("function findPath("):script.index("function copyStyle(")]
        cases = list(itertools.product(range(3), range(3), range(3), (False, True)))
        result = evaluate_js(functions + """
            function art(name, key) {return {name, key, typename:'ArtLayer'};}
            function group(name, layers) {return {name, layers, typename:'LayerSet'};}
            const prefix = '样式-Target-来自-';
            console.log(JSON.stringify(input.map(([native, exact, prefixCount, reverse]) => {
                var reference = [group('Sample', []), ...Array.from({length:native}, (_, i) => art('Sample','n'+i))];
                var generated = [
                    group(prefix + 'materials_Sample', []),
                    ...Array.from({length:exact}, (_, i) => art(prefix + 'materials_Sample', 'e'+i)),
                    ...Array.from({length:prefixCount}, (_, i) => art(prefix + 'legacy'+i, 'p'+i))
                ];
                if (reverse) {reference.reverse(); generated.reverse();}
                var doc = {layers:[art('materials','wrong-type'), group('materials',reference),
                                   group('参考材质库-模型0707',generated)]};
                var selected = findReferenceStyle(doc, 'Target', 'materials/Sample');
                return selected ? selected.key : null;
            })));
        """, cases)
        for (native, exact, prefix, reverse), actual in zip(cases, result, strict=True):
            with self.subTest(native=native, exact=exact, prefix=prefix, reverse=reverse):
                # Prefix lookup includes all exact candidates, so a duplicate
                # exact name cannot become an arbitrary lower-rank selection.
                expected = "n0" if native == 1 else "e0" if exact == 1 else "p0" if exact + prefix == 1 else None
                self.assertEqual(actual, expected)

    def test_only_workspace_bind_supports_a_subsequent_save(self):
        from test_a1_properties import MOCK_FILES

        script = load_template(ASSETS / "photoshop_import_workspace_asset_template.jsx")
        spec = dict(role="magic_wand_helper", path="/helper.pdf", group="选区辅助", name="helper",
                    visible=False, antiAlias=False, marker="/import.done")
        job = dict(workspace_psd="/work/方案.psd", registration_report="/registration", document_name="A1", dpi=600)
        result = evaluate_js(MOCK_FILES + """
            var vm = require('node:vm');
            function simulateBinding(before, save) {
                files['/job'] = JSON.stringify(input.job);
                var trace = [], bound = before, source, app;
                var group = {name:'选区辅助', typename:'LayerSet', layers:[]};
                var target = {name:'A1', layers:[group], width:{value:100}, height:{value:100},
                    get fullName() { if (!bound) throw new Error('unsaved'); return new File(bound); },
                    saveAs(path, _options, copy) { trace.push(['saveAs', path.fsName, copy]); if (!copy) bound = path.fsName; },
                    save() { if (!bound) throw new Error('no PSD path'); trace.push(['save', bound]); }};
                source = {width:target.width, height:target.height,
                    activeLayer:{duplicate(dest) {
                        if (dest !== target) throw new Error('wrong destination');
                        return {move(g) { if (g !== group) throw new Error('wrong group'); }};
                    }},
                    close() { trace.push('closed helper'); app.documents.pop(); }};
                app = {documents:[target], activeDocument:target, preferences:{},
                    open() { this.documents.push(source); this.activeDocument = source; return source; }};
                var sandbox = {app, File, Units:{PIXELS:1}, DialogModes:{NO:1}, BitsPerChannelType:{EIGHT:8},
                    CropToType:{MEDIABOX:1}, OpenDocumentMode:{RGB:1}, SaveOptions:{DONOTSAVECHANGES:1},
                    ElementPlacement:{PLACEATBEGINNING:1,INSIDE:2}, BlendMode:{NORMAL:1},
                    PDFOpenOptions:function(){}, PhotoshopSaveOptions:function(){}};
                var spec = JSON.stringify(Object.assign({}, input.spec, {saveWorkspace:save}));
                vm.runInNewContext(input.script.replace('__JOB_PATH__', '"/job"')
                    .replace('__WORKSPACE_IMPORT_SPEC__', spec), sandbox);
                var persisted = true;
                try { app.activeDocument.save(); } catch (error) { persisted = false; }
                return {trace, bound, persisted, active:app.activeDocument === target};
            }
            console.log(JSON.stringify(input.cases.map(args => simulateBinding(...args))));
        """, dict(script=script, spec=spec, job=job,
                  cases=list(itertools.product((None, job["workspace_psd"]), (False, True)))))
        for (before, save), actual in zip(itertools.product((None, job["workspace_psd"]), (False, True)),
                                          result, strict=True):
            with self.subTest(bound=before, save=save):
                target = job["workspace_psd"]
                expected = target if save else before
                trace = ["closed helper"]
                if save:
                    trace.append(["saveAs", target, False])
                if expected:
                    trace.append(["save", target])
                self.assertEqual(actual, dict(trace=trace, bound=expected, persisted=expected is not None, active=True))

    def test_busy_photoshop_guard_runs_before_any_host_mutation(self):
        names = ("check_workspace.jsx", "photoshop_workspace_template.jsx",
                 "photoshop_resume_workspace_template.jsx")
        scripts = [load_template(ASSETS / name) for name in names]
        cases = list(itertools.product(range(len(scripts)), (0, 1, 2, 9)))
        traces = evaluate_js("""
            var vm = require('node:vm');
            console.log(JSON.stringify(input.cases.map(([template, count]) => {
                var calls = [], status = 'complete';
                var docs = Array.from({length:count}, () => ({close() {calls.push('close');}}));
                docs.add = function() {calls.push('add');};
                var app = {documents:docs, open() {calls.push('open');}};
                app.preferences = {set rulerUnits(_) {calls.push('preferences');}};
                var sandbox = {app, Units:{PIXELS:1}, DialogModes:{NO:1},
                    File:function() {throw new Error('sandbox stopped at file read');}};
                try {vm.runInNewContext(input.scripts[template].replace('__JOB_PATH__', '"/job"'),sandbox);}
                catch (error) {status = error.message;}
                return [status, calls, app.displayDialogs === 1];
            })));
        """, dict(cases=cases, scripts=scripts))
        for (template, count), (status, calls, dialog_setting) in zip(cases, traces, strict=True):
            with self.subTest(script=names[template], count=count):
                if count:
                    self.assertIn("empty Photoshop session", status)
                    self.assertEqual(calls, [])
                    self.assertFalse(dialog_setting)
                elif template:
                    self.assertEqual(status, "sandbox stopped at file read")
                    self.assertTrue(dialog_setting)
                    self.assertEqual(calls, ["preferences"] if template == 1 else [])
                else:
                    self.assertEqual((status, calls), ("complete", []))


def installation_fixture(root):
    package, workspace = root / "package", root / "workspace"
    workspace.mkdir()
    assets = package / "assets"
    assets.mkdir(parents=True)
    agents = package / "agents"
    agents.mkdir()
    (package / "SKILL.md").write_bytes(b"# Inert example skill")
    (agents / "openai.yaml").write_bytes(b"fixture: true")
    (assets / "extra.txt").write_bytes(b"nested file")
    manifest = agents / "skill-files.txt"
    manifest.write_bytes(b"SKILL.md\nagents/openai.yaml\nagents/skill-files.txt\nassets/extra.txt\n")
    return package, workspace, manifest


def tree_snapshot(root):
    return {path.relative_to(root).as_posix(): None if path.is_dir() else path.read_bytes()
            for path in root.rglob("*")}


class PublishHostProofs(unittest.TestCase):
    def test_install_conflict_preserves_entire_workspace_in_either_target_order(self):
        locations = (".agents/skills", ".claude/skills")
        for ordered, conflict, edit in itertools.product(
            itertools.permutations(locations), locations, (b"Edited locally", b"")
        ):
            with self.subTest(order=ordered, conflict=conflict, edit=edit), TemporaryDirectory() as td:
                package, workspace, _ = installation_fixture(Path(td))
                target = workspace / conflict / install_skill.NAME
                shutil.copytree(package, target)
                (target / "SKILL.md").write_bytes(edit)
                sealed = tree_snapshot(workspace)
                with patch.object(install_skill, "ROOT", package), \
                        patch.object(install_skill, "TARGETS", dict(zip(("codex", "claude-code"), ordered))), \
                        redirect_stdout(io.StringIO()):
                    with self.assertRaisesRegex(FileExistsError, "Local installation differs"):
                        install_skill.install(workspace, "all")
                self.assertEqual(tree_snapshot(workspace), sealed)

    def test_package_manifest_path_acceptance_is_a_closed_table(self):
        # Each malformed path is tested in an otherwise explicit complete package.
        with TemporaryDirectory() as td:
            root = Path(td).resolve()
            package, workspace, manifest = installation_fixture(root)
            outside = root / "outside.txt"
            outside.write_bytes(b"outside")
            valid = manifest.read_bytes()
            cases = {
                "../outside.txt": ValueError,
                "assets/../../outside.txt": ValueError,
                outside.as_posix(): ValueError,
                "Z:extra.txt": ValueError,
                "assets\\extra.txt": ValueError,
                "assets/./extra.txt": ValueError,
                "assets//extra.txt": ValueError,
                "assets/extra.txt/": ValueError,
                "assets/extra.txt": ValueError,
                "assets": FileNotFoundError,
                "assets/missing.txt": FileNotFoundError,
            }
            with patch.object(install_skill, "ROOT", package), redirect_stdout(io.StringIO()):
                for entry, error in cases.items():
                    with self.subTest(entry=entry):
                        manifest.write_bytes(valid + entry.encode("utf-8") + b"\n")
                        with self.assertRaises(error):
                            install_skill.install(workspace, "all")
                        self.assertEqual(tree_snapshot(workspace), {})
                manifest.write_bytes(valid)
                package_doc = package / "SKILL.md"
                baseline = package_doc.read_bytes()
                package_doc.write_bytes(b"# Package\n\n[Missing installed reference](assets/omitted.txt)")
                (package / "assets/omitted.txt").write_bytes(b"not listed")
                with self.assertRaisesRegex(ValueError, "Missing package link"):
                    install_skill.install(workspace, "all")
                self.assertEqual(tree_snapshot(workspace), {})
                (package / "assets/omitted.txt").unlink()
                package_doc.write_bytes(baseline)
                install_skill.install(workspace, "all")
                install_skill.install(workspace, "all", check_only=True)
            self.assertEqual(outside.read_bytes(), b"outside")
            expected = tree_snapshot(package)
            for relative in set(install_skill.TARGETS.values()):
                self.assertEqual(tree_snapshot(workspace / relative / install_skill.NAME), expected)

    def test_invalid_second_target_prevents_first_publication_in_every_path_prefix_case(self):
        for depth, check in itertools.product(range(1, 4), (False, True)):
            with self.subTest(prefix=depth, check_only=check), TemporaryDirectory() as td:
                package, workspace, _ = installation_fixture(Path(td))
                second = Path(".claude/skills") / install_skill.NAME
                blocked = workspace.joinpath(*second.parts[:depth])
                blocked.parent.mkdir(parents=True, exist_ok=True)
                blocked.write_bytes(b"existing regular file")
                if check:
                    first = workspace / ".agents/skills" / install_skill.NAME
                    first.parent.mkdir(parents=True)
                    shutil.copytree(package, first)
                before = tree_snapshot(workspace)
                with patch.object(install_skill, "ROOT", package), redirect_stdout(io.StringIO()):
                    with self.assertRaises(NotADirectoryError) as failed:
                        install_skill.install(workspace, "all", check_only=check)
                self.assertEqual(str(failed.exception), str(blocked.resolve()))
                self.assertEqual(tree_snapshot(workspace), before)

    def test_publication_rejects_reserved_names_without_case_dependence(self):
        devices = ("CON", "PRN", "AUX", "NUL", *(f"{prefix}{i}" for prefix in ("COM", "LPT") for i in range(1, 10)))
        review = ("Stage", "关闭效果", "关闭门头投影", "建筑门头白底")
        reserved = (*devices, *(name + ".PSD" for name in devices), *review)
        allowed = ("Stage 2", "AUXILIARY", "COM10", "LPT10", "NUL-lawn", "场地方案")
        for name in reserved:
            for spelling in {name.lower(), name.upper(), name.swapcase()}:
                with self.subTest(name=spelling), self.assertRaises(ValueError):
                    safe_name(spelling)
        for name in allowed:
            with self.subTest(name=name):
                self.assertEqual(safe_name(name), name)
