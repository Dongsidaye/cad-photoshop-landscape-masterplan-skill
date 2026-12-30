from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import unicodedata
import uuid
from pathlib import Path


CLASSES = ("building", "hard_light", "hard_medium", "hard_dark", "hard", "runway", "lawn", "shrub", "water")
IMPORT_ROLES = ("building_first_floor", "texture_hard", "texture_runway", "texture_green", "texture_water", "magic_wand_helper")
PIPELINE_REQUIRED_EXPORTS = {"select_all", "select_building", "select_hard", "select_green"}
LISP_DIRECTORY = Path(__file__).resolve().parent
# Digests of the released helpers after CRLF normalization. Update deliberately
# with the corresponding bundled source change.
LISP_DIGESTS = {
    "inspect_dwg.lsp": "291a97aeae9a706ba7e9de419bb1f7d2090ea8d63b808b1a011907f6274c15e2",
    "prepare_plot.lsp": "2820c49822727ee31bb00754fb97c568c40684ea9d7e9dd4309cc8b48a637c33",
    "plot_hard_hatches.lsp": "03a7030c6b90fec4306584423f31be27db0255b1671230e482194dd0b6fd03ba",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_pikepdf():
    deps = Path(__file__).resolve().parents[2] / "python_deps"
    if deps.exists():
        sys.path.insert(0, str(deps))
    import pikepdf
    return pikepdf


def accoreconsole_path(explicit: str | None = None) -> Path:
    candidates = [
        Path(explicit) if explicit else None,
        Path("D:/cad2025/AutoCAD 2025/accoreconsole.exe"),
        Path("C:/Program Files/Autodesk/AutoCAD 2025/accoreconsole.exe"),
        Path("C:/Program Files/Autodesk/AutoCAD 2024/accoreconsole.exe"),
    ]
    for candidate in candidates:
        if candidate and candidate.exists():
            return candidate
    raise FileNotFoundError("AutoCAD Core Console was not found")


def read_text_auto(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "mbcs"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", errors="replace")


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def cad_script_argument(value: str, field: str) -> str:
    if not isinstance(value, str) or any(
        unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for char in value
    ):
        raise ValueError(f"Invalid AutoCAD script argument: {field}")
    return value


def lisp_string(value: str, field: str) -> str:
    value = cad_script_argument(value, field).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{value}"'


def bundled_lisp_commands(*names: str) -> tuple[str, ...]:
    """Emit trusted-path setup and loads only for intact packaged CAD helpers."""
    directory = LISP_DIRECTORY
    try:
        canonical = directory.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise RuntimeError("Bundled AutoLISP directory is unavailable") from error
    if canonical != directory or not directory.is_dir():
        raise RuntimeError("Bundled AutoLISP directory is not canonical")
    value = cad_script_argument(directory.as_posix(), "bundled AutoLISP directory")
    if (value.startswith("//") or any(char in value for char in ';*?"<>|\\')
            or any(part.endswith((".", " ")) for part in directory.parts[1:])):
        raise ValueError("Ambiguous bundled AutoLISP directory")
    loads = []
    for name in names:
        if not isinstance(name, str) or name not in LISP_DIGESTS:
            raise ValueError("Unknown bundled AutoLISP helper")
        path = directory / name
        try:
            if path.is_symlink() or path.resolve(strict=True) != path or not path.is_file():
                raise RuntimeError(f"Bundled AutoLISP helper is not a canonical file: {name}")
            sha = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        except OSError as error:
            raise RuntimeError(f"Bundled AutoLISP helper is unavailable: {name}") from error
        if sha != LISP_DIGESTS[name]:
            raise RuntimeError(f"Bundled AutoLISP integrity check failed: {name}")
        loads.append(f"(load {lisp_string(path.as_posix(), 'bundled AutoLISP helper')})")
    trusted_path = lisp_string(";" + value, "bundled AutoLISP directory")
    return (f'(setvar "TRUSTEDPATHS" (strcat (getvar "TRUSTEDPATHS") {trusted_path}))', *loads)


def decode_console(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")) or data.count(b"\x00") > len(data) // 4:
        return data.decode("utf-16", errors="replace")
    for encoding in ("utf-8", "gb18030", "mbcs"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", errors="replace")


def run_accoreconsole(dwg: Path, script: Path, executable: str | None, timeout: int) -> None:
    source = dwg.resolve()
    token = uuid.uuid4().hex
    working = source.with_name(f".{source.stem}.codex-{token}{source.suffix}")
    shutil.copy2(source, working)
    try:
        result = subprocess.run(
            [str(accoreconsole_path(executable)), "/i", str(working), "/s", str(script.resolve())],
            capture_output=True,
            timeout=timeout,
        )
    finally:
        prefix = f".{source.stem}.codex-{token}"
        for candidate in source.parent.iterdir():
            if candidate.name.startswith(prefix) and candidate.is_file() and candidate.parent.resolve() == source.parent:
                try:
                    candidate.unlink()
                except OSError:
                    pass
    stdout = decode_console(result.stdout)
    stderr = decode_console(result.stderr)
    script.with_suffix(".console.log").write_text(stdout + stderr, encoding="utf-8")
    if result.returncode != 0:
        raise RuntimeError(f"AutoCAD Core Console failed ({result.returncode}):\n{stdout}\n{stderr}")
