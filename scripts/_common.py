from __future__ import annotations

import json
import subprocess
from pathlib import Path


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


def run_accoreconsole(dwg: Path, script: Path, executable: str | None, timeout: int) -> None:
    result = subprocess.run(
        [str(accoreconsole_path(executable)), "/i", str(dwg.resolve()), "/s", str(script.resolve())],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if result.returncode != 0:
        raise RuntimeError(f"AutoCAD Core Console failed ({result.returncode}):\n{result.stdout}\n{result.stderr}")
