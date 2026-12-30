#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from _common import CLASSES, IMPORT_ROLES
from photoshop_mcp_client import PhotoshopMcpSession
from summarize_selection_reports import parse_selection_report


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
        marker_text = marker.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        marker_text = ""
    fatal = next((line.removeprefix("fatal=") for line in marker_text.splitlines() if line.startswith("fatal=")), None)
    if fatal is not None:
        raise RuntimeError(f"Photoshop failed during {script.name}: {fatal}")


def classification_completed(report: Path, since: float = 0) -> bool:
    try:
        if report.stat().st_mtime < since:
            return False
        text = report.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return False
    result = parse_selection_report(text, report.stem)
    return result["complete"] and result["errors"] == 0


def workspace_roles(job: dict) -> tuple[str, ...]:
    """Select only declared overlays. The helper saves the workspace and must be last."""
    pdfs = job.get("pdfs")
    if not isinstance(pdfs, dict):
        raise ValueError("Missing semantic PDF dictionary")
    selected = []
    for role in IMPORT_ROLES:
        required = role == "magic_wand_helper"
        path = job.get(role) if required else pdfs.get(role)
        if path is None and not required:
            continue
        if not isinstance(path, str) or not path.strip():
            raise ValueError(f"Missing or invalid workspace path: {role}")
        selected.append(role)
    return tuple(selected)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the generated A1/600dpi Photoshop job end to end.")
    parser.add_argument("--job", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--step-timeout", type=int, default=1800)
    resume = parser.add_mutually_exclusive_group()
    resume.add_argument("--resume-workspace", action="store_true")
    resume.add_argument("--resume-finalize", action="store_true")
    args = parser.parse_args()

    job_path = Path(args.job).resolve()
    job = json.loads(job_path.read_text(encoding="utf-8"))
    imports = () if args.resume_workspace or args.resume_finalize else workspace_roles(job)
    output = Path(args.output_dir).resolve()
    reports = Path(job["class_reports_dir"])
    reports.mkdir(parents=True, exist_ok=True)
    if args.resume_workspace or args.resume_finalize:
        created = job_path.stat().st_mtime
        completed = {
            name for name in CLASSES
            if classification_completed(
                reports / f"{name}.txt",
                max(created, (output / f"photoshop-apply-{name}.jsx").stat().st_mtime),
            )
        }
        if args.resume_finalize:
            remaining = [name for name in CLASSES if name not in completed]
            if remaining:
                raise RuntimeError(f"Missing, outdated or unsuccessful classification reports: {', '.join(remaining)}")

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
            for role in imports:
                submit(session, output / f"photoshop-import-{role}.jsx", output / f"photoshop-import-{role}.done", args.step_timeout)
        if not args.resume_finalize:
            for class_name in CLASSES:
                report = reports / f"{class_name}.txt"
                script = output / f"photoshop-apply-{class_name}.jsx"
                if args.resume_workspace and class_name in completed:
                    print(f"Skipping completed Photoshop class: {class_name}")
                    continue
                submit(session, script, report, args.step_timeout)
                if not classification_completed(report):
                    raise RuntimeError(f"Missing, incomplete or unsuccessful classification report: {report.name}")
        if job.get("reference_psd"):
            submit(session, output / "photoshop-apply-reference-styles.jsx", Path(job["style_done"]), args.step_timeout)
        submit(session, output / "photoshop-finalize.jsx", Path(job["preview_jpg"]), args.step_timeout)
    print(job["final_psd"])


if __name__ == "__main__":
    main()
