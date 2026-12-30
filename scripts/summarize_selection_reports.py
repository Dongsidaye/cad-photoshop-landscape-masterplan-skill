#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path


if __package__:
    from ._common import CLASSES as CLASS_NAMES
else:
    from _common import CLASSES as CLASS_NAMES


def report_classes(reports: Path):
    # Old exports contain only a single paving class. Partial new exports
    # must remain detectable rather than being silently treated as legacy.
    shades = [name for name in CLASS_NAMES if name.startswith("hard_")]
    if any((reports / f"{name}.txt").is_file() for name in shades):
        return CLASS_NAMES
    return tuple(name for name in CLASS_NAMES if name not in shades)


def read_count(line: str, key: str) -> int | None:
    match = re.fullmatch(rf"{key}=([0-9]{{1,10}})", line)
    return int(match[1]) if match else None


def parse_selection_report(text: str, class_name: str) -> dict:
    lines = text.splitlines()
    requested = read_count(lines[1], "requested") if len(lines) > 1 else None
    records = {}
    row_count = 0
    for line in lines:
        row = re.fullmatch(r"([^\s=;]+)=(accepted|rejected|error);.*", line)
        if row:
            region, outcome = row.groups()
            records[region] = outcome
            row_count += 1
    totals = Counter(records.values())
    complete = False
    expected_class = bool(lines) and lines[0] == f"class={class_name}"
    completed_marker = bool(lines) and lines[-1] == "completed=true"
    if expected_class and completed_marker and len(lines) >= 4:
        footer = 2
        if len(lines) >= 6 and lines[-2].startswith("errors="):
            footer = 4
        accepted = read_count(lines[-footer], "accepted")
        if footer == 2:
            counts_match = accepted == totals["accepted"]
        else:
            counts_match = (
                accepted == totals["accepted"]
                and read_count(lines[-3], "rejected") == totals["rejected"]
                and read_count(lines[-2], "errors") == totals["error"]
            )
        complete = counts_match and len(records) == row_count == requested == len(lines) - 2 - footer
    summary_length = 4 if completed_marker else 3
    if expected_class and requested is not None and len(lines) == summary_length:
        # Keep older summary totals available for diagnosis. Resume still
        # requires a terminal result for every requested region.
        accepted = read_count(lines[2], "accepted")
        if accepted is not None and accepted <= requested:
            totals["accepted"] = accepted
    return {
        "requested": requested or 0,
        "accepted": totals["accepted"],
        "rejected": totals["rejected"],
        "errors": totals["error"],
        "complete": complete,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Summarize Photoshop Magic Wand acceptance reports.")
    parser.add_argument("--reports-dir", required=True)
    parser.add_argument("--registration-report", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    reports = Path(args.reports_dir).resolve()
    classes = {}
    for name in report_classes(reports):
        try:
            report = (reports / f"{name}.txt").read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            report = ""
        classes[name] = parse_selection_report(report, name)
    incomplete = [name for name, item in classes.items() if not item["complete"]]
    registration = Path(args.registration_report).read_text(encoding="utf-8")
    result = {
        "registration_ok": "ok=true" in registration.splitlines(),
        "registration_bounds_identical": len(set(re.findall(r"=(\d+,\d+,\d+,\d+)$", registration, re.M))) == 1,
        "classes": classes,
        "reports_complete": not incomplete,
        "accepted_total": sum(item["accepted"] for item in classes.values()),
        "rejected_total": sum(item["rejected"] for item in classes.values()),
        "errors_total": sum(item["errors"] for item in classes.values()),
    }
    output = Path(args.output).resolve()
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output)
    if incomplete:
        raise SystemExit(f"Missing or incomplete classification reports: {', '.join(incomplete)}")


if __name__ == "__main__":
    main()
