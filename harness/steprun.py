#!/usr/bin/env python3
"""Execute one arm's runbook (steps.yaml) inside a benchmark VM and log every step.

Each step runs over ssh in the VM, the operator's shell. The runner is only a
stopwatch and a recorder: the runbook is the operator's work.

steps.yaml:
  arm: nebari
  components: [nic, ...]          # what the operator integrates (counted)
  steps:
    - id: write-config
      kind: edit                  # command | edit | ui | decision | wait | verify
      security: false
      desc: Write the Nebari config
      file: ~/nebari-config.yaml  # edit only
      content: |                  # edit only; ${VARS} are substituted
        ...
    - id: deploy
      kind: command
      run: nic deploy -f ~/nebari-config.yaml   # ${VARS} substituted
      timeout: 1800
      ui_equivalent: "..."        # ui only: the console action this script stands in for

Writes <out>/steps.jsonl, <out>/authored/<id>__<file>, <out>/output/<id>.log.
Exit code 0 if every step succeeded.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import string
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

COUNTED = {"command", "edit", "ui", "decision"}
KINDS = COUNTED | {"wait", "verify"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def authored_lines(text: str) -> int:
    return sum(1 for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#"))


def ssh(base: list[str], script: str, timeout: int, log: Path, stdin: str | None = None) -> int:
    """Run a bash script in the VM. Output goes to log. Returns rc (124 on timeout)."""
    remote = "bash -c " + shlex.quote("set -euo pipefail\n" + script)
    with log.open("ab") as fh:
        try:
            p = subprocess.run(base + [remote], input=stdin.encode() if stdin is not None else None,
                               stdout=fh, stderr=subprocess.STDOUT, timeout=timeout)
            return p.returncode
        except subprocess.TimeoutExpired:
            fh.write(f"\n[steprun] timeout after {timeout}s\n".encode())
            return 124


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--ssh", required=True, help="ssh command prefix, e.g. 'ssh -i key bench@1.2.3.4'")
    ap.add_argument("--var", action="append", default=[], help="KEY=VALUE for ${KEY} substitution")
    ap.add_argument("--from-step", help="resume: skip steps before this id (development only)")
    ap.add_argument("--until-step", help="stop after this id (demo recordings: the camera takes over)")
    args = ap.parse_args()

    book = yaml.safe_load(Path(args.steps).read_text())
    vars_ = dict(kv.split("=", 1) for kv in args.var)
    out = Path(args.out)
    (out / "authored").mkdir(parents=True, exist_ok=True)
    (out / "output").mkdir(parents=True, exist_ok=True)
    base = shlex.split(args.ssh)
    journal = (out / "steps.jsonl").open("a")

    ids = [s["id"] for s in book["steps"]]
    if len(ids) != len(set(ids)):
        sys.exit("duplicate step ids in runbook")
    skipping = bool(args.from_step)

    for n, step in enumerate(book["steps"], 1):
        sid, kind = step["id"], step["kind"]
        if kind not in KINDS:
            sys.exit(f"{sid}: unknown kind {kind}")
        if skipping and sid != args.from_step:
            continue
        skipping = False

        sub = lambda s: string.Template(s).safe_substitute(vars_)  # noqa: E731
        log = out / "output" / f"{n:02d}-{sid}.log"
        rec = {"n": n, "id": sid, "kind": kind, "counted": kind in COUNTED,
               "security": bool(step.get("security", False)), "desc": step.get("desc", ""),
               "start": now()}
        t0 = time.monotonic()
        timeout = int(step.get("timeout", 900))

        if kind == "edit":
            path, content = step["file"], sub(step["content"])
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", path.strip("~/"))
            (out / "authored" / f"{n:02d}-{sid}__{safe}").write_text(content)
            rec.update(file=path, lines_authored=authored_lines(content))
            q = path.replace("~", "$HOME", 1) if path.startswith("~") else path
            rc = ssh(base, f'mkdir -p "$(dirname "{q}")"; cat > "{q}"', timeout, log, stdin=content)
        elif kind == "decision":
            rc = 0  # recorded, nothing to execute
        else:
            script = sub(step.get("run", "true"))
            rc = ssh(base, script, timeout, log)
            if kind == "ui":
                rec["ui_equivalent"] = step.get("ui_equivalent", "")

        rec.update(end=now(), seconds=round(time.monotonic() - t0, 3), rc=rc)
        journal.write(json.dumps(rec) + "\n")
        journal.flush()
        status = "ok" if rc == 0 else f"FAILED rc={rc}"
        print(f"[{n:02d}] {kind:8s} {sid:40s} {rec['seconds']:8.1f}s {status}", flush=True)
        if rc != 0:
            print(f"see {log}", file=sys.stderr)
            return 1
        if args.until_step and sid == args.until_step:
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
