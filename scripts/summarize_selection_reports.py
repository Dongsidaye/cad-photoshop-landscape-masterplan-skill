#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Summarize Photoshop Magic Wand acceptance reports.")
    parser.add_argument("--reports-dir", required=True)
    parser.add_argument("--registration-report", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    reports = Path(args.reports_dir).resolve()
    classes = {}
    for name in report_classes(reports):
        text = (reports / f"{name}.txt").read_text(encoding="utf-8")
        requested = re.search(r"^requested=(\d+)$", text, re.M)
        classes[name] = {
            "requested": int(requested.group(1)) if requested else 0,
            "accepted": len(re.findall(r"=accepted;", text)),
            "rejected": len(re.findall(r"=rejected;", text)),
            "errors": len(re.findall(r"=error;", text)),
        }
    registration = Path(args.registration_report).read_text(encoding="utf-8")
    result = {
        "registration_ok": "ok=true" in registration.splitlines(),
        "registration_bounds_identical": len(set(re.findall(r"=(\d+,\d+,\d+,\d+)$", registration, re.M))) == 1,
        "classes": classes,
        "accepted_total": sum(item["accepted"] for item in classes.values()),
        "rejected_total": sum(item["rejected"] for item in classes.values()),
        "errors_total": sum(item["errors"] for item in classes.values()),
    }
    output = Path(args.output).resolve()
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
