#!/usr/bin/env python3
"""Summarize runs/ into results/summary.csv and results/summary.md.

Only passing runs feed the headline numbers. Failed runs are counted per arm as
development attempts.
"""
from __future__ import annotations

import csv
import json
import statistics
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import yaml

root = Path(__file__).resolve().parents[1]


def runbook_counts(arm: str) -> dict:
    book = yaml.safe_load((root / "arms" / arm / "steps.yaml").read_text())
    counted = [s for s in book["steps"] if s["kind"] in {"command", "edit", "ui", "decision"}]
    edits = [s for s in counted if s["kind"] == "edit"]
    lines = sum(sum(1 for l in s.get("content", "").splitlines() if l.strip() and not l.strip().startswith("#")) for s in edits)
    return {"steps": len(counted), "security_steps": sum(bool(s.get("security")) for s in counted),
            "files_authored": len(edits), "lines_authored": lines, "components": len(book.get("components", []))}


def run_seconds(run: Path) -> float | None:
    recs = [json.loads(l) for l in (run / "steps.jsonl").read_text().splitlines() if l.strip()]
    if not recs:
        return None
    t = lambda s: datetime.fromisoformat(s)  # noqa: E731
    return (t(recs[-1]["end"]) - t(recs[0]["start"])).total_seconds()


def main():
    by_arm = defaultdict(lambda: {"pass": [], "fail": 0})
    for run in sorted((root / "runs").glob("*/meta.json")):
        meta = json.loads(run.read_text())
        d = run.parent
        if meta.get("result") == "pass":
            by_arm[meta["arm"]]["pass"].append(run_seconds(d))
        else:
            by_arm[meta["arm"]]["fail"] += 1

    rows = []
    for arm in sorted(p.name for p in (root / "arms").iterdir() if (p / "steps.yaml").exists()):
        c = runbook_counts(arm)
        secs = [s for s in by_arm[arm]["pass"] if s is not None]
        rows.append({"arm": arm, **c, "passing_runs": len(secs), "failed_attempts": by_arm[arm]["fail"],
                     "exec_minutes_median": round(statistics.median(secs) / 60, 1) if secs else "",
                     "exec_minutes_min": round(min(secs) / 60, 1) if secs else "",
                     "exec_minutes_max": round(max(secs) / 60, 1) if secs else ""})

    out = root / "results"
    with (out / "summary.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    hdr = list(rows[0])
    md = ["| " + " | ".join(hdr) + " |", "|" + "---|" * len(hdr)]
    md += ["| " + " | ".join(str(r[h]) for h in hdr) + " |" for r in rows]
    (out / "summary.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
