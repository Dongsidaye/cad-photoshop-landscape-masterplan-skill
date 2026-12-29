from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import uuid
from pathlib import Path


CLASSES = ("building", "hard_light", "hard_medium", "hard_dark", "hard", "runway", "lawn", "shrub", "water")
IMPORT_ROLES = ("building_first_floor", "texture_hard", "texture_runway", "texture_green", "texture_water", "magic_wand_helper")
PIPELINE_REQUIRED_EXPORTS = {"select_all", "select_building", "select_hard", "select_green"}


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


def script_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/")


def trust_lisp_directory(path: Path) -> str:
    directory = script_path(path.resolve().parent).replace('"', '\\"')
    return f'(setvar "TRUSTEDPATHS" (strcat (getvar "TRUSTEDPATHS") ";{directory}"))'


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
