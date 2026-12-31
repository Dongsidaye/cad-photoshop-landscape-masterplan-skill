"""Exercise AutoCAD bundle checks without starting the host."""
from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from hypothesis import example, given, settings, strategies as st

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import _common
import inspect_dwg
import plot_hard_material_pdfs as hatch
import plot_master_pdf as plot


HELPERS = ("inspect_dwg.lsp", "prepare_plot.lsp", "plot_hard_hatches.lsp")
SYNTHETIC_LABEL = st.text(alphabet="ABC123 线材", min_size=1, max_size=10)
CONTROLS = st.sampled_from(("\r", "\n", "\0", "\t", "\x85", "\u2028", "\u202e"))


def copy_helpers(root):
    root.mkdir()
    for name in HELPERS:
        (root / name).write_bytes((SCRIPTS / name).read_bytes())
    return root


def call_main(module, *arguments):
    with patch.object(sys, "argv", [module.__name__, *map(str, arguments)]), redirect_stdout(io.StringIO()):
        module.main()


def cli_inputs(root):
    drawing = root / "synthetic.dwg"
    drawing.write_bytes(b"fixture")
    manifest = dict(dwg=str(drawing), frame=[1, 2, 120, 80], frame_layer="frame",
                    pdf_media=["ISO_A1_841x594"])
    hard = dict(source_layer="hatch layer",
                materials={name: {"styles": [name]} for name in ("light", "medium", "dark")})
    return drawing, manifest, hard


def write_inputs(root, manifest, hard):
    for name, value in (("manifest.json", manifest), ("materials.json", hard)):
        (root / name).write_text(json.dumps(value), encoding="utf-8")


def call_entry(root, entry, drawing, *arguments):
    if entry == "inspect":
        call_main(inspect_dwg, "--dwg", drawing, "--output", root / "result.json", *arguments)
    elif entry == "master":
        call_main(plot, "--manifest", root / "manifest.json", "--output", root / "result.pdf", *arguments)
    else:
        call_main(hatch, "--manifest", root / "manifest.json", "--hard-material-manifest",
                  root / "materials.json", "--output-dir", root / "hatch", *arguments)


class LispIntegrity(unittest.TestCase):
    @settings(max_examples=8, deadline=None)
    @given(st.permutations(HELPERS), st.sets(st.sampled_from(HELPERS)), SYNTHETIC_LABEL)
    @example(HELPERS, set(HELPERS), "绘 图")
    def test_bundled_helpers_allow_lf_and_crlf_in_the_canonical_directory(self, order, crlf, label):
        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            bundle = copy_helpers(root / f"Bundle {label} end")
            for name in HELPERS:
                path = bundle / name
                content = path.read_bytes().replace(b"\r\n", b"\n")
                path.write_bytes(content.replace(b"\n", b"\r\n") if name in crlf else content)

            with patch.object(_common, "LISP_DIRECTORY", bundle):
                commands = _common.bundled_lisp_commands(*order)
            trusted = f'(setvar "TRUSTEDPATHS" (strcat (getvar "TRUSTEDPATHS") ";{bundle.as_posix()}"))'
            self.assertEqual(commands, ('(setq cpv2-prior-trust (getvar "TRUSTEDPATHS"))', trusted,
                             *(f'(load "{(bundle / name).as_posix()}")' for name in order),
                             '(setvar "TRUSTEDPATHS" cpv2-prior-trust)'))
            self.assertNotIn("SECURELOAD", "\n".join(commands))

    @settings(max_examples=12, deadline=None)
    @given(st.sampled_from((("inspect", "inspect_dwg.lsp"), ("master", "prepare_plot.lsp"),
                            ("hatch", "prepare_plot.lsp"), ("hatch", "plot_hard_hatches.lsp"))),
           st.booleans(), SYNTHETIC_LABEL)
    @example(("hatch", "plot_hard_hatches.lsp"), False, "A")
    def test_altered_or_missing_helper_rejected_before_console_start(self, use, remove, label):
        entry, name = use
        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            bundle = copy_helpers(root / "bundle")
            path = bundle / name
            if remove:
                path.unlink()
            else:
                path.write_bytes(path.read_bytes() + f"\n; test fixture {label}\n".encode())
            drawing, manifest, hard = cli_inputs(root)
            write_inputs(root, manifest, hard)
            with patch.object(_common, "LISP_DIRECTORY", bundle), \
                    patch.object(inspect_dwg, "run_accoreconsole") as inspect_console, \
                    patch.object(plot, "run_accoreconsole") as plot_console:
                with self.assertRaisesRegex(RuntimeError, name):
                    call_entry(root, entry, drawing)
                inspect_console.assert_not_called()
                plot_console.assert_not_called()
            self.assertFalse(list(root.rglob("*.scr")))
            self.assertFalse(list(root.rglob("*.pdf")))

    @settings(max_examples=8, deadline=None)
    @given(st.sampled_from(HELPERS), SYNTHETIC_LABEL, st.booleans())
    def test_only_named_helper_in_unambiguous_canonical_directory_can_be_trusted(self, name, label, canonical):
        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            bundle = copy_helpers(root / f"Bundle {label} end")
            outside = root / name
            outside.write_bytes((bundle / name).read_bytes())
            subdir = root / "neighbor"
            subdir.mkdir()
            with patch.object(_common, "LISP_DIRECTORY", bundle):
                for path in (outside.as_posix(), f"../{name}", f"sub/{name}"):
                    with self.assertRaisesRegex(ValueError, "Unknown bundled AutoLISP helper"):
                        _common.bundled_lisp_commands(path)
            if canonical:
                path = copy_helpers(root / f"Bundle;{label} end")
                error = ValueError
            else:
                path = subdir / ".." / bundle.name
                error = RuntimeError
            with patch.object(_common, "LISP_DIRECTORY", path):
                with self.assertRaisesRegex(error, "directory"):
                    _common.bundled_lisp_commands(name)

    @settings(max_examples=5, deadline=None)
    @given(st.sampled_from(HELPERS))
    def test_link_to_identical_helper_is_refused(self, name):
        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            bundle = copy_helpers(root / "bundle")
            original = bundle / name
            outside = root / name
            original.replace(outside)
            try:
                original.symlink_to(outside)
            except OSError:
                self.skipTest("file symlinks unavailable")
            with patch.object(_common, "LISP_DIRECTORY", bundle):
                with self.assertRaisesRegex(RuntimeError, "not a canonical file"):
                    _common.bundled_lisp_commands(name)

    @settings(max_examples=18, deadline=None)
    @given(st.sampled_from(("inspect_frame", "plot_device", "plot_style", "plot_media",
                           "hatch_layer", "hatch_frame", "last_hatch_style")), CONTROLS)
    @example("last_hatch_style", "\u2028")
    @example("inspect_frame", "\n")
    def test_script_control_characters_fail_before_any_console_call(self, field, control):
        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            drawing, manifest, hard = cli_inputs(root)
            text = "cad" + control + "name"
            options = []
            if field == "inspect_frame":
                entry, options = "inspect", ["--frame-layer", text]
            elif field == "plot_media":
                entry = "master"
                manifest["pdf_media"] = ["ISO_A1_841x594_" + text]
            elif field in ("plot_device", "plot_style"):
                entry, options = "master", ["--device" if field == "plot_device" else "--plot-style", text]
            else:
                entry = "hatch"
                if field == "hatch_layer":
                    hard["source_layer"] = text
                elif field == "hatch_frame":
                    manifest["frame_layer"] = text
                else:
                    hard["materials"]["dark"]["styles"] = [text]
            write_inputs(root, manifest, hard)
            with patch.object(inspect_dwg, "run_accoreconsole") as inspect_console, \
                    patch.object(plot, "run_accoreconsole") as plot_console:
                with self.assertRaisesRegex(ValueError, "Invalid AutoCAD script argument"):
                    call_entry(root, entry, drawing, *options)
                inspect_console.assert_not_called()
                plot_console.assert_not_called()
            self.assertFalse(list(root.rglob("*.scr")))

    @settings(max_examples=8, deadline=None)
    @given(SYNTHETIC_LABEL, st.sampled_from(('"', '\\')))
    def test_lisp_strings_quote_printable_delimiters(self, label, delimiter):
        value = f"{label}{delimiter}材"
        self.assertEqual(_common.lisp_string(value, "synthetic label"), f'"{label}\\{delimiter}材"')
