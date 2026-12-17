#!/usr/bin/env python3
"""Clip C/D: one capability, two ways. The pack on Nebari (arm nebari-ak) or
the same software wired by hand on the like-for-like platform (diy-full-ak).

One continuous recording per arm, starting from "platform ready, users exist"
(everything before --start ran off camera via demo/prepare.sh --until), ending
with alice signing in to the registry console through Keycloak. On camera the
driver performs the runbook's own steps: it types each command step's script
into a real shell on the VM, opens each authored file in vim and pages through
it, and shows each wait as a kubectl watch until the runbook's wait condition
holds. The clock in the tmux status bar is the stopwatch.

    demo/prepare.sh --arm nebari-ak   --name c --until clone-gitops-repo
    demo/clip_pack.py --arm nebari-ak   --name c
    demo/prepare.sh --arm diy-full-ak --name d --until create-group-and-users
    demo/clip_pack.py --arm diy-full-ak --name d

Users and passwords are the runbook's (alice/bob, bench-<user>-pw).
"""
from __future__ import annotations

import argparse
import math
import string
import subprocess
import time

import yaml
from playwright.sync_api import sync_playwright

import lib
from lib import hold, log, wait_until

FIRST_ON_CAMERA = {"nebari-ak": "create-pack-secrets", "diy-full-ak": "create-registry-client"}
CA_SECRET = {"nebari-ak": "nebari-root-ca", "diy-full-ak": "root-ca"}

ap = argparse.ArgumentParser()
ap.add_argument("--arm", required=True, help="nebari-ak or diy-full-ak, or a variant of one (nebari-ak-fixed2, ...)")
ap.add_argument("--name", default="demo")
ap.add_argument("--no-record", action="store_true")
ap.add_argument("--start", help="first runbook step on camera (default: the arm's first capability step)")
args = ap.parse_args()
# A variant arm (same runbook on a patched NIC build) uses its base arm's camera settings.
base = next((k for k in sorted(FIRST_ON_CAMERA, key=len, reverse=True) if args.arm == k or args.arm.startswith(k + "-")), None)
if base is None:
    ap.error(f"--arm must be one of {sorted(FIRST_ON_CAMERA)} or a variant of one")

env = lib.load_env(args.name)
vm = lib.VM(env)
state = lib.DEMO / "state" / args.name
shots = lib.OUT / f"clip-{args.arm}-{args.name}-shots"
shots.mkdir(parents=True, exist_ok=True)
book = yaml.safe_load((lib.DEMO.parent / "arms" / args.arm / "steps.yaml").read_text())
vars_ = {k: v for k, v in env.items()}
vars_["VM_IP"] = env["IP"]
for line in (lib.DEMO.parent / "infra/versions.env").read_text().splitlines():
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        vars_.setdefault(k, v)
sub = lambda t: string.Template(t).safe_substitute(vars_)  # noqa: E731

start = args.start or FIRST_ON_CAMERA[base]
ids = [s["id"] for s in book["steps"]]
on_camera = [s for s in book["steps"][ids.index(start):] if s["kind"] != "verify"]
log(f"on camera: {[s['id'] for s in on_camera]}")

# --- off camera: the authored files exist (the camera shows them in vim) ------
for s in on_camera:
    if s["kind"] == "edit":
        path = s["file"].replace("~", "$HOME", 1)
        vm.run(f'mkdir -p "$(dirname {path})"; cat > {path}', stdin=sub(s["content"]))
        log(f"wrote {s['file']} ({lib.authored_lines(sub(s['content']))} lines) for the editor scene")

if base == "diy-full-ak":
    # the runbook's kcadm session (create-realm) must still be valid for the on-camera client step
    vm.run("kc() { kubectl -n keycloak exec sts/keycloak-keycloakx -- /opt/keycloak/bin/kcadm.sh \"$@\" --config /tmp/kcadm.config; }; "
           "pw=$(kubectl -n keycloak get secret keycloak-admin -o jsonpath='{.data.password}' | base64 -d); "
           "kc config credentials --server http://localhost:8080 --realm master --user admin --password \"$pw\" >/dev/null 2>&1")
    log("kcadm session refreshed (off camera)")

display = lib.Display().start()
term = lib.Terminal(vm.ssh_cmd()).start()
# The window is sized before ssh has a pty, so the remote shell can keep the
# launch size and readline then wraps long typed lines in the wrong place.
# Once the prompt is up, resize twice so the new size reaches the remote pty.
term.wait_prompt(timeout=60, why="the remote shell prompt")
term.fit(width=lib.W - 2 * lib.EDGE - 20)
time.sleep(1)
term.fit()
time.sleep(1)
rec = None if args.no_record else lib.Recorder(f"clip-{args.arm}").start()
mark = rec.mark if rec else (lambda what: log(f"mark: {what}"))
t_first = None
hold(3, "opening shot: empty prompt, platform ready")


def type_script(script: str) -> None:
    """Types a step's script line by line into the real shell, then waits for the prompt."""
    lines = [ln for ln in script.rstrip("\n").splitlines() if ln.strip()]
    vm.run("rm -f ~/.last_rc")
    for i, ln in enumerate(lines):
        term.type(ln, pause_before=1.0 if i == 0 else 0.35)
        if not ln.rstrip().endswith("\\"):
            # a complete command: let it return before typing the next one, or the
            # typed-ahead text is echoed under the running command and readline
            # redraws it with the prompt in the middle
            term.wait_prompt(timeout=900)
    rc = vm.out("cat ~/.last_rc 2>/dev/null || echo none")
    if rc != "0":
        raise RuntimeError(f"the step's last command returned {rc} on camera; see the recording")


def show_file(path: str, lines: int) -> None:
    term.type(f"vim {path}")
    hold(6, "viewer reads the top of the file")
    rows = term.rows() - 2
    for _ in range(max(0, math.ceil(lines / (rows / 2)) - 2)):
        term.key("ctrl+d")
        hold(4, "next half page")
    hold(2, "end of file")
    term.type(":q", pause_before=0.5)


def watch_until(script: str, what: str) -> None:
    """A kubectl watch on camera while the runbook's own wait script decides when it is done."""
    # every application, so the viewer sees the platform's apps Healthy and the
    # new one appear once Argo CD's Git poll picks the commit up
    term.type("watch -n 5 kubectl -n argocd get applications")
    proc = subprocess.Popen(vm.ssh_cmd().split() + ["bash", "-c", "set -euo pipefail\n" + script],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait_until(lambda: proc.poll() is not None, 1800, 5, what)
    if proc.returncode != 0:
        raise RuntimeError(f"wait step failed rc={proc.returncode}")
    hold(6, "viewer sees Healthy")
    term.key("ctrl+c")
    term.wait_prompt(timeout=30)


for s in on_camera:
    sid, kind = s["id"], s["kind"]
    mark(f"{sid} ({kind}): {s.get('desc', '')}")
    if t_first is None:
        t_first = time.monotonic()
    if kind in ("command", "ui"):
        type_script(sub(s["run"]))
        hold(1.5, "output settles")
    elif kind == "edit":
        show_file(s["file"], lib.authored_lines(sub(s["content"])))
    elif kind == "wait":
        watch_until(sub(s["run"]), s.get("desc", sid))
    elif kind == "decision":
        pass
log(f"runbook steps on camera took {(time.monotonic() - t_first) / 60:.1f} min")

# --- the result: alice signs in through Keycloak, is an administrator ----------
ca = state / "ca.crt"
vm.run(f"kubectl -n cert-manager get secret {CA_SECRET[base]} -o jsonpath='{{.data.ca\\.crt}}' | base64 -d > ~/ca.crt")
subprocess.run(vm.ssh_cmd().split() + ["cat ~/ca.crt"], stdout=ca.open("wb"), check=True)
lib.trust_ca(ca)
mark("browser: registry console")
with sync_playwright() as p:
    ctx = lib.browser(p, str(state / "chromium-alice"), lib.EDGE, lib.EDGE, lib.W - 2 * lib.EDGE, lib.H - 2 * lib.EDGE)
    page = ctx.new_page()
    page.goto(f"https://artifacts.{vm.domain}/login", wait_until="networkidle")
    hold(4, "registry sign-in page: Sign in with Keycloak")
    page.click("button:has-text('Keycloak'), a:has-text('Keycloak')")
    page.wait_for_selector("#username", timeout=30000)
    hold(2, "the same Keycloak")
    lib.keycloak_login(page, "alice", "bench-alice-pw")
    page.wait_for_url(f"https://artifacts.{vm.domain}/**", timeout=60000)
    page.wait_for_load_state("networkidle")
    mark("alice signed in: administrator dashboard")
    hold(6, "console dashboard as alice (team-a: administrator)")
    lib.screenshot(shots / "01-console-alice.png")
    page.locator("a[href='/repositories']").first.click()
    page.wait_for_load_state("networkidle")
    hold(5, "the repositories, PyPI index included")
    lib.screenshot(shots / "02-repositories.png")
    lib.site_info(ctx.wid)
    hold(4, "connection is secure")
    lib.screenshot(shots / "03-secure.png")
    lib.x("xdotool", "key", "Escape")
    hold(3, "closing shot")
    ctx.close()
mark("end")
if rec:
    rec.stop()
    log(f"recorded {rec.mp4}  sheet {rec.sheet()}")
term.stop()
