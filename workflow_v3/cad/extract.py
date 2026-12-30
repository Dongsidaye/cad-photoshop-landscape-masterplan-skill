"""Export DWG/DXF model-space geometry to the landscape canvas JSON."""

import argparse
from collections import Counter
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

import ezdxf
from ezdxf.enums import InsertUnits
from ezdxf.lldxf.const import DXF2000

from .geometry import export_entities, find_frame, layer_state


def locate_core_console(explicit):
    if explicit:
        return explicit.resolve(strict=True)
    on_path = shutil.which("accoreconsole.exe")
    if on_path:
        return Path(on_path)
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Autodesk\AutoCAD\R24.3") as root:
            for index in range(winreg.QueryInfoKey(root)[0]):
                subkey = winreg.EnumKey(root, index)
                with winreg.OpenKey(root, subkey) as product:
                    try:
                        path = Path(winreg.QueryValueEx(product, "AcadLocation")[0]) / "accoreconsole.exe"
                    except FileNotFoundError:
                        continue
                    if path.is_file():
                        return path
    except (ImportError, FileNotFoundError):
        pass
    raise FileNotFoundError("AutoCAD 2024 Core Console was unavailable. Use --accoreconsole or pass a DXF.")


def complete_dxf(path):
    if not path.is_file():
        return False
    with path.open("rb") as source:
        source.seek(max(0, path.stat().st_size - 64))
        return source.read().rstrip().endswith(b"\nEOF")


def run_dxfout(executable, work, timeout, audit=False):
    output = work / ("audited.dxf" if audit else "converted.dxf")
    prefix = "_.AUDIT\n_Yes\n" if audit else ""
    script = work / "export.scr"
    script.write_text(f"{prefix}_.DXFOUT\n{output.as_posix()}\n16\n_.QUIT\n_No\n", encoding="utf-8")
    result = subprocess.run(
        [str(executable), "/i", str(work / "source.dwg"), "/s", str(script), "/l", "en-US"],
        cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, timeout=timeout, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return output, result.returncode


@contextmanager
def source_dxf(source, console=None, prepared=None, timeout=240):
    if prepared is not None:
        yield prepared, "provided_dxf_of_dwg"
        return
    if source.suffix.lower() == ".dxf":
        yield source, "read_dxf"
        return

    executable = locate_core_console(console)
    with tempfile.TemporaryDirectory(prefix="landscape-cad-", ignore_cleanup_errors=True) as temporary:
        work = Path(temporary)
        shutil.copyfile(source, work / "source.dwg")
        if sha256(work / "source.dwg") != sha256(source):
            raise ValueError("The source drawing changed during the copy")
        dxf_file, first_return_code = run_dxfout(executable, work, timeout)
        if complete_dxf(dxf_file):
            yield dxf_file, "autocad_2024_dxfout"
            return
        recovered, audit_return_code = run_dxfout(executable, work, timeout, audit=True)
        if complete_dxf(recovered):
            yield recovered, "autocad_2024_audit_copy_dxfout"
            return
        raise ValueError("Core Console did not produce a complete DXF after conversion and auditing the copy "
                         f"(exit codes {first_return_code}, {audit_return_code})")


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def model_units(doc, pixels_per_wcs_unit):
    """Record a DXF header declaration separately from the pixel transform."""
    version = doc.loaded_dxfversion
    supported = version is not None and version >= DXF2000
    # ezdxf may create a default header or upgrade older DXF versions.
    code = doc.header.get("$INSUNITS") if supported else None
    if not supported:
        status = "unsupportedVersion"
    elif code is None:
        status = "missing"
    elif code == InsertUnits.Unitless:
        status = "unitless"
    elif code in set(InsertUnits):
        status = "declared"
    else:
        status = "unknownCode"
    return {
        "source": "dxfHeader",
        "status": status,
        "insunits": code,
        "pixelsPerWcsUnit": pixels_per_wcs_unit,
    }


def write_json(destination, header, entities, layer_rows, omitted):
    count = 0
    temporary = None
    options = {"ensure_ascii": False, "separators": (",", ":"), "allow_nan": False}
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", delete=False,
                                         prefix=f".{destination.name}.", suffix=".tmp",
                                         dir=destination.parent) as stream:
            temporary = Path(stream.name)
            stream.write(json.dumps(header, **options)[:-1])
            stream.write(',\n"entities":[\n')
            for entity in entities:
                if count:
                    stream.write(",\n")
                stream.write(json.dumps(entity, **options))
                count += 1
            footer = {"layers": list(layer_rows.values()),
                      "diagnostics": {"omitted": dict(omitted), "entity_count": count}}
            stream.write("\n],\n")
            stream.write(json.dumps(footer, **options)[1:])
            stream.write("\n")
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return count


def extract(source, destination, width=3600, frame_layer=None, console=None, prepared=None, timeout=240):
    source = source.resolve(strict=True)
    destination = destination.resolve()
    if source.suffix.lower() not in {".dwg", ".dxf"}:
        raise ValueError("The input must be a DWG or DXF file")
    if destination == source or destination.suffix.lower() != ".json":
        raise ValueError("Set the output to a JSON file separate from the source drawing")
    if width <= 0:
        raise ValueError("Width must be positive")
    if timeout <= 0:
        raise ValueError("Timeout must be positive")
    if prepared is not None and (source.suffix.lower() != ".dwg" or prepared.suffix.lower() != ".dxf"):
        raise ValueError("--prepared-dxf requires a DWG source and a separately converted DXF")
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_hash = sha256(source)
    with source_dxf(source, console, prepared, timeout) as (dxf_file, method):
        doc = ezdxf.readfile(dxf_file)
        layers = layer_state(doc)
        transform = find_frame(doc, layers, width, frame_layer)
        header = {
            "width": transform.width, "height": transform.height,
            "dpi": 600 * width / 19867,
            "schema_version": 1,
            "source": {
                "name": source.name, "sha256": source_hash, "format": source.suffix.lower()[1:],
                "conversion": method, "dxf_version": doc.dxfversion,
                "dxf_sha256": source_hash if dxf_file == source else sha256(dxf_file),
            },
            "transform": transform.metadata(),
            "modelUnits": model_units(doc, transform.scale),
        }
        omitted = Counter()
        count = write_json(destination, header, export_entities(doc, layers, transform, omitted), layers, omitted)
    if sha256(source)!=source_hash:
        raise ValueError("Source changed during extraction. Discard the intermediate geometry and retry.")
    return header, count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--width", type=int, default=3600)
    parser.add_argument("--frame-layer")
    parser.add_argument("--accoreconsole", type=Path)
    parser.add_argument("--prepared-dxf", type=Path,
                        help="Previously converted DXF corresponding to --input DWG. Records both fingerprints.")
    parser.add_argument("--timeout", type=int, default=240)
    args = parser.parse_args(argv)
    try:
        header, count = extract(args.input, args.output, args.width, args.frame_layer,
                                args.accoreconsole, args.prepared_dxf, args.timeout)
    except (OSError, ValueError, ezdxf.DXFError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"CAD extraction failed: {error}\n")
    print(f"{header['width']} × {header['height']} at {header['dpi']:.2f} DPI, {count} entities")


if __name__ == "__main__":
    main()
