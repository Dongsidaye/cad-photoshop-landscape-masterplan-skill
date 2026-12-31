#!/usr/bin/env python3
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from _common import (bundled_lisp_commands, cad_script_argument, checked_frame, file_prompt,
                     lisp_string, load_pikepdf, run_accoreconsole, sha256_file)


def choose_a1_media(names: list[str]) -> str:
    matches = [name for name in names if re.search(r"(?:^|_)A1(?:_|$)", name, re.I)]
    preferred = [name for name in matches if "841" in name and "594" in name and "full" in name.lower()]
    if preferred:
        return preferred[0]
    sized = [name for name in matches if "841" in name and "594" in name]
    if sized:
        return sized[0]
    if matches:
        return matches[0]
    return "ISO_full_bleed_A1_(841.00_x_594.00_MM)"


@dataclass(frozen=True)
class HatchIsolation:
    layer: str
    frame: str
    styles: tuple[str, ...]

    @classmethod
    def from_manifest(cls, layer: str, frame: str, styles: list[str]) -> HatchIsolation:
        if not isinstance(styles, list):
            raise ValueError("Hatch styles must be a list")
        return cls(cad_script_argument(layer, "Hatch source layer"),
                   cad_script_argument(frame, "Hatch frame layer"),
                   tuple(cad_script_argument(style, "Hatch style") for style in styles))

    def command(self, window) -> str:
        layer = lisp_string(self.layer, "Hatch source layer")
        frame = lisp_string(self.frame, "Hatch frame layer")
        styles = " ".join(lisp_string(style, "Hatch style") for style in self.styles)
        x1, y1, x2, y2 = checked_frame(window)
        return f"(cpv2-isolate-hatch-styles {layer} {frame} '({styles}) '({x1} {y1}) '({x2} {y2}))"


def _revision(path):
    try:
        state = path.stat()
    except FileNotFoundError:
        return None
    return state.st_dev, state.st_ino, state.st_size, state.st_mtime_ns


@contextmanager
def _publish_slot(output, previous):
    """Serialize this tool's final revision check and replace, never the CAD job."""
    lock = output.with_suffix(".plot.lock")
    try:
        lock.touch(exist_ok=False)
    except FileExistsError as error:
        raise RuntimeError(f"PDF publication already in progress: {lock}") from error
    try:
        if _revision(output) != previous:
            raise RuntimeError("The PDF destination changed during plotting")
        yield
    finally:
        lock.unlink(missing_ok=True)


def validate_native_pdf(path, frame, isolate=None):
    """Check the A1 and layer contract before replacing any existing PDF."""
    pdf_api = load_pikepdf()
    try:
        with pdf_api.Pdf.open(path, attempt_recovery=False) as pdf:
            if len(pdf.pages) != 1:
                raise ValueError("expected one page")
            page = pdf.pages[0]
            unit = float(page.get("/UserUnit", 1)) * 25.4 / 72
            x, y, right, top = map(float, page.mediabox)
            size = sorted(((right-x)*unit, (top-y)*unit))
            if not all(math.isclose(v, target, abs_tol=2) for v, target in zip(size, (594, 841))):
                raise ValueError("expected an A1 page")
            content = page.get("/Contents")
            streams = content if isinstance(content, pdf_api.Array) else [content]
            if not any(isinstance(s, pdf_api.Stream) and s.get("/Length", 0) > 0 for s in streams):
                raise ValueError("page has no drawing content")
            groups = pdf.Root.get("/OCProperties", {}).get("/OCGs", [])
            names = {str(group.get("/Name", "")).casefold() for group in groups
                     if group.get("/Type") == "/OCG"}
            if not names or "" in names or (frame and frame.casefold() not in names):
                raise ValueError("missing native layers or registration frame")
            if isolate and names != {isolate.frame.casefold(), isolate.layer.casefold()}:
                raise ValueError("unexpected layers in isolated Hatch plot")
    except (pdf_api.PdfError, ValueError, AttributeError, TypeError, KeyError) as error:
        raise RuntimeError(f"Invalid native layered PDF: {error}") from error


def plot_pdf(manifest, output, args, isolate: HatchIsolation | None = None):
    """Keep native page geometry and freshness checks identical across all plots."""
    dwg = Path(manifest["dwg"])
    expected = getattr(args, "expected_dwg_sha256", None) or manifest.get("dwg_sha256")
    if expected and sha256_file(dwg) != expected:
        raise RuntimeError("DWG changed after inspection; re-run the layer confirmation workflow before plotting")
    xmin, ymin, xmax, ymax = checked_frame(manifest["frame"])
    orientation = "L" if xmax - xmin >= ymax - ymin else "P"
    media = cad_script_argument(choose_a1_media(manifest.get("pdf_media", [])), "plot media")
    device = cad_script_argument(args.device, "plot device")
    plot_style = cad_script_argument(args.plot_style, "plot style")
    cad_script_argument(str(output), "plot output")
    if output.suffix.lower() != ".pdf" or output.resolve() == dwg.resolve():
        raise ValueError("A native plot needs a PDF destination separate from the source drawing")
    output.parent.mkdir(parents=True, exist_ok=True)
    helpers = ["prepare_plot.lsp"]
    if isolate is not None:
        helpers.append("plot_hard_hatches.lsp")
    prompts = [
        "FILEDIA", "0", "CMDDIA", "0", "BACKGROUNDPLOT", "0", "TILEMODE", "1",
        *bundled_lisp_commands(*helpers), "(cpv2-prepare-plot)", *([isolate.command(manifest["frame"])] if isolate else []),
        "_.-PLOT", "_Y", "Model", device, media, "M", orientation, "N", "W",
        f"{xmin},{ymin}", f"{xmax},{ymax}", "F", "C", "Y", plot_style,
        "Y" if getattr(args,"plot_lineweights",False) else "N", "A",
    ]
    end = ["Y", "Y", *(["(cpv2-restore-hatch-styles)"] if isolate else []), "_.QUIT", "_Y", ""]
    previous = _revision(output)
    markers = {"CADPS_PREPARED"}
    if isolate is not None:
        markers.add("CADPS_HATCH_ISOLATED")
    # Always plot to a never-used sibling directory. A touched old PDF and a
    # freshly rendered PDF with the old timestamp must not be confused.
    with TemporaryDirectory(prefix=".plot-", dir=output.parent) as td:
        candidate = Path(td).resolve() / output.name
        script = candidate.with_suffix(".plot.scr")
        def write_script(path):
            path_arg = file_prompt(path)
            script.write_text("\n".join([*prompts, path_arg, *end]) + "\n", encoding="utf-8-sig")
        write_script(candidate)
        run_accoreconsole(dwg, script, args.accoreconsole, args.timeout)
        saved = output.with_suffix(".plot.scr")
        log = script.with_suffix(".console.log")
        if log.is_file():
            markers.difference_update(line.strip() for line in log.read_text(encoding="utf-8").splitlines())
        if not candidate.is_file() or candidate.is_symlink() or not candidate.stat().st_size:
            raise RuntimeError(f"AutoCAD did not create a fresh PDF: {output}")
        if markers:
            raise RuntimeError(f"Missing AutoCAD layer preparation receipt: {sorted(markers)}")
        validate_native_pdf(candidate, manifest.get("frame_layer"), isolate)
        if expected and sha256_file(dwg) != expected:
            raise RuntimeError("DWG changed during plotting")
        with _publish_slot(output, previous):
            write_script(output)
            log.replace(saved.with_suffix(".console.log"))
            script.replace(saved)
            candidate.replace(output)
    return media, orientation


def main() -> None:
    parser = argparse.ArgumentParser(description="Plot one native layered AutoCAD PDF using 0000-tukuang as the fixed window.")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--device", default="DWG To PDF.pc3")
    parser.add_argument("--plot-style", default="monochrome.ctb")
    parser.add_argument("--plot-lineweights", action="store_true", help="Enable AutoCAD object/CTB lineweights. Disabled by default for thin Photoshop linework.")
    parser.add_argument("--expected-dwg-sha256", help="Reject plotting if the DWG revision changed after layer confirmation.")
    parser.add_argument("--accoreconsole")
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()

    manifest_path = Path(args.manifest).resolve()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    output = Path(args.output).resolve()
    media, orientation = plot_pdf(manifest, output, args)
    print(json.dumps({"pdf": str(output), "media": media, "orientation": orientation}, ensure_ascii=False))


if __name__ == "__main__":
    main()
