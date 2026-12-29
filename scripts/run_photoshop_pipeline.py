#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

from _common import CLASSES, IMPORT_ROLES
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


def classification_completed(report: Path, since: float = 0) -> bool:
    try:
        if report.stat().st_mtime < since:
            return False
        lines = report.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return False
    fields = [line for line in lines if line.startswith(("class=", "requested=", "accepted=", "completed=", "fatal="))]
    if len(fields) != 4 or fields[0] != "class="+report.stem or lines[-1] != "completed=true" or fields[-1] != lines[-1]:
        return False
    requested = re.fullmatch(r"requested=([0-9]{1,10})", fields[1])
    accepted = re.fullmatch(r"accepted=([0-9]{1,10})", fields[2])
    return bool(requested and accepted and int(accepted[1]) <= int(requested[1]))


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

    with PhotoshopMcpSession(timeout=90) as session:
        # The original runner closed every document without saving. Preflight
        # even an older workspace script on resume, without touching user files.
        result = session.execute(Path(__file__).resolve().parents[1] / "assets" / "check_workspace.jsx", timeout=90)
        if isinstance(result, dict) and result.get("isError"):
            raise RuntimeError(f"Photoshop workspace is unavailable: {result}")
        if args.resume_workspace or args.resume_finalize:
            submit(session, output / "photoshop-resume-workspace.jsx", Path(job["workspace_open_done"]), args.step_timeout)
        else:
            submit(session, output / "photoshop-open-workspace.jsx", Path(job["workspace_open_done"]), args.step_timeout)
            for role in IMPORT_ROLES:
                submit(session, output / f"photoshop-import-{role}.jsx", output / f"photoshop-import-{role}.done", args.step_timeout)
        if not args.resume_finalize:
            for class_name in CLASSES:
                report = reports / f"{class_name}.txt"
                script = output / f"photoshop-apply-{class_name}.jsx"
                if args.resume_workspace and classification_completed(report, max(job_path.stat().st_mtime, script.stat().st_mtime)):
                    print(f"Skipping completed Photoshop class: {class_name}")
                    continue
                submit(session, script, report, args.step_timeout)
                if not classification_completed(report):
                    raise RuntimeError(f"Missing or incomplete classification report: {report.name}")
        if job.get("reference_psd"):
            submit(session, output / "photoshop-apply-reference-styles.jsx", Path(job["style_done"]), args.step_timeout)
        submit(session, output / "photoshop-finalize.jsx", Path(job["preview_jpg"]), args.step_timeout)
    print(job["final_psd"])


if __name__ == "__main__":
    main()
