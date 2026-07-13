#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from photoshop_mcp_client import execute_script


def wait_for(path: Path, started: float, timeout: int) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and path.stat().st_mtime >= started - 1:
            return
        time.sleep(5)
    raise TimeoutError(f"Photoshop did not create {path} within {timeout} seconds")


def submit(script: Path, marker: Path, timeout: int) -> None:
    marker.unlink(missing_ok=True)
    started = time.time()
    try:
        execute_script(script, timeout=90)
    except (RuntimeError, TimeoutError):
        # Photoshop MCP has a short transport timeout; JSX continues in Photoshop.
        pass
    wait_for(marker, started, timeout)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the generated A1/600dpi Photoshop job end to end.")
    parser.add_argument("--job", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--step-timeout", type=int, default=1800)
    args = parser.parse_args()

    job_path = Path(args.job).resolve()
    job = json.loads(job_path.read_text(encoding="utf-8"))
    output = Path(args.output_dir).resolve()
    reports = Path(job["class_reports_dir"])
    reports.mkdir(parents=True, exist_ok=True)

    skill_root = Path(__file__).resolve().parents[1]
    execute_script(skill_root / "assets" / "close_all_without_saving.jsx")
    submit(output / "photoshop-open-workspace.jsx", Path(job["workspace_psd"]), args.step_timeout)
    for class_name in ("building", "hard_light", "hard_medium", "hard_dark", "hard", "runway", "lawn", "shrub", "water"):
        submit(output / f"photoshop-apply-{class_name}.jsx", reports / f"{class_name}.txt", args.step_timeout)
    if job.get("reference_psd"):
        submit(output / "photoshop-apply-reference-styles.jsx", Path(job["style_done"]), args.step_timeout)
    submit(output / "photoshop-finalize.jsx", Path(job["preview_jpg"]), args.step_timeout)
    print(job["final_psd"])


if __name__ == "__main__":
    main()
