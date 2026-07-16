#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from photoshop_mcp_client import PhotoshopMcpSession


def wait_for(path: Path, started: float, timeout: int) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and path.stat().st_mtime >= started - 1:
            return
        time.sleep(5)
    raise TimeoutError(f"Photoshop did not create {path} within {timeout} seconds")


def submit(session: PhotoshopMcpSession, script: Path, marker: Path, timeout: int) -> None:
    marker.unlink(missing_ok=True)
    started = time.time()
    try:
        result = session.execute(script, timeout=90)
        if isinstance(result, dict) and result.get("isError"):
            if "Script execution timeout" not in str(result):
                raise RuntimeError(f"Photoshop MCP rejected {script.name}: {result}")
    except TimeoutError:
        # Photoshop MCP has a short transport timeout; JSX continues in Photoshop.
        pass
    except RuntimeError:
        if not (marker.exists() and marker.stat().st_mtime >= started - 1):
            raise
    if not (marker.exists() and marker.stat().st_mtime >= started - 1):
        wait_for(marker, started, timeout)
    try:
        marker_text = marker.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        marker_text = ""
    if "fatal=" in marker_text:
        fatal = next((line.removeprefix("fatal=") for line in marker_text.splitlines() if line.startswith("fatal=")), "unknown Photoshop error")
        raise RuntimeError(f"Photoshop failed during {script.name}: {fatal}")


def classification_completed(report: Path) -> bool:
    if not report.exists():
        return False
    try:
        lines = report.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return False
    return "completed=true" in lines


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the generated A1/600dpi Photoshop job end to end.")
    parser.add_argument("--job", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--step-timeout", type=int, default=1800)
    parser.add_argument("--resume-workspace", action="store_true")
    parser.add_argument("--resume-finalize", action="store_true")
    args = parser.parse_args()

    job_path = Path(args.job).resolve()
    job = json.loads(job_path.read_text(encoding="utf-8"))
    output = Path(args.output_dir).resolve()
    reports = Path(job["class_reports_dir"])
    reports.mkdir(parents=True, exist_ok=True)

    skill_root = Path(__file__).resolve().parents[1]
    with PhotoshopMcpSession(timeout=90) as session:
        session.execute(skill_root / "assets" / "close_all_without_saving.jsx", timeout=90)
        if args.resume_workspace or args.resume_finalize:
            submit(session, output / "photoshop-resume-workspace.jsx", Path(job["workspace_open_done"]), args.step_timeout)
        else:
            submit(session, output / "photoshop-open-workspace.jsx", Path(job["workspace_open_done"]), args.step_timeout)
            for role in ("building_first_floor", "texture_hard", "texture_runway", "texture_green", "texture_water", "magic_wand_helper"):
                submit(session, output / f"photoshop-import-{role}.jsx", output / f"photoshop-import-{role}.done", args.step_timeout)
        if not args.resume_finalize:
            for class_name in ("building", "hard_light", "hard_medium", "hard_dark", "hard", "runway", "lawn", "shrub", "water"):
                report = reports / f"{class_name}.txt"
                if args.resume_workspace and classification_completed(report):
                    print(f"Skipping completed Photoshop class: {class_name}")
                    continue
                submit(session, output / f"photoshop-apply-{class_name}.jsx", report, args.step_timeout)
        if job.get("reference_psd"):
            submit(session, output / "photoshop-apply-reference-styles.jsx", Path(job["style_done"]), args.step_timeout)
        submit(session, output / "photoshop-finalize.jsx", Path(job["preview_jpg"]), args.step_timeout)
    print(job["final_psd"])


if __name__ == "__main__":
    main()
