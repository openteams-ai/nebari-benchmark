#!/usr/bin/env python3
"""Clip B: a pack goes in, and access follows group membership.

One continuous recording: the pack's Application file in the GitOps repo with
one profile limited to team-a, commit and push, Argo CD syncing it to Healthy,
then analyst-a (in team-a) and analyst-b (not) side by side at the JupyterHub
profile picker: one sees "Large Instance", the other does not.

    demo/clip_b.py --name demo [--no-record] [--argo auto|ui|terminal]

Prerequisite: clip A on the same VM (platform up, demo users created). The
off-camera prep here is the runbook's clone-gitops-repo step plus writing the
pack file (demo/files/data-science-pack.yaml), uncommitted.
"""
from __future__ import annotations

import argparse
import string
import time

from playwright.sync_api import sync_playwright

import lib
from lib import hold, log, wait_until, x

ap = argparse.ArgumentParser()
ap.add_argument("--name", default="demo")
ap.add_argument("--no-record", action="store_true")
ap.add_argument("--argo", choices=["ui", "terminal"], default="ui",
                help="show the sync in the Argo CD UI (Keycloak SSO as platform-admin) or as a kubectl watch")
args = ap.parse_args()

env = lib.load_env(args.name)
vm = lib.VM(env)
state = lib.DEMO / "state" / args.name
shots = lib.OUT / f"clip-b-{args.name}-shots"
shots.mkdir(parents=True, exist_ok=True)
PACK = "clusters/bench/apps/data-science-pack.yaml"
HUB = f"https://hub.{vm.domain}/hub/spawn"

# --- off camera: clone the repo NIC populated, stage the pack file ------------
if vm.out("test -d ~/gitops && echo yes") != "yes":
    vm.run("GIT_SSH_COMMAND='ssh -i ~/.ssh/nebari-gitops -o StrictHostKeyChecking=no' git clone -q ssh://git@%s/srv/git/bench.git ~/gitops" % vm.ip)
vm.run("cd ~/gitops && git config user.name analyst && git config user.email analyst@example.test && "
       "git config core.sshCommand 'ssh -i ~/.ssh/nebari-gitops -o StrictHostKeyChecking=no'")
pack = string.Template((lib.DEMO / "files/data-science-pack.yaml").read_text()).safe_substitute(
    DOMAIN=vm.domain, DATA_SCIENCE_PACK_VERSION=env["DATA_SCIENCE_PACK_VERSION"])
vm.run(f"mkdir -p ~/gitops/$(dirname {PACK}); cat > ~/gitops/{PACK}", stdin=pack)
vm.create_demo_users()  # idempotent; clip A normally did this
if args.argo == "ui":
    vm.fix_argocd_oidc_ca()  # off camera; see README "What is not on camera"
log("prepared: ~/gitops with the pack file staged, demo users present")
use_argo_ui = args.argo == "ui"

ca = vm.export_ca(state / "ca.crt")
lib.trust_ca(ca)

display = lib.Display().start()
term = lib.Terminal(vm.ssh_cmd()).start()
rec = None if args.no_record else lib.Recorder("clip-b").start()
mark = rec.mark if rec else log

try:
    hold(3, "opening shot")
    term.type("cd ~/gitops && git status --short")
    hold(3)

    # 1. The pack's lines
    mark("pack file opened")
    term.type(f"vim {PACK}")
    hold(4, "top of the pack file")
    term.type("/slug: large-instance", pause_before=0.5)  # jump to the gated profile
    term.type("zz", enter=False, pause_before=0.4)        # centre it: name, access, groups in one view
    hold(10, "viewer reads access: yaml / groups: [team-a]")
    lib.screenshot(shots / "01-pack-lines.png")
    term.type(":q", pause_before=0.3)
    hold(1.5)

    # 2. Adding it
    mark("commit and push")
    term.type(f"git add {PACK}")
    term.type('git commit -q -m "Add the data-science pack; Large Instance for team-a"')
    term.type("git push -q origin main")
    hold(4)
    wait_until(lambda: not vm.running("git push"), timeout=120, interval=3, why="push to finish")

    with sync_playwright() as p:
        if use_argo_ui:
            mark("argo cd ui")
            ctx = lib.browser(p, "argocd", lib.EDGE, lib.EDGE, lib.W - 2 * lib.EDGE, lib.H - 2 * lib.EDGE)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(f"https://argocd.{vm.domain}/login", wait_until="load", timeout=60_000)
            hold(2.5, "argo cd sign-in: the same keycloak")
            page.click("button:has-text('KEYCLOAK')")
            lib.keycloak_login(page, "platform-admin", "demo-platform-admin-pw")
            page.wait_for_url("**/applications**", timeout=60_000)
            hold(3, "argo cd applications list")
            # Argo CD polls Git every 3 min; the list page updates live, so the new tile appears
            # on its own. Only then does the details page exist (before that Argo CD answers
            # "permission denied" for an unknown application).
            wait_until(lambda: vm.out("kubectl -n argocd get application data-science-pack -o name 2>/dev/null"),
                       timeout=600, interval=10, why="argo cd to pick up the pack from git")
            hold(6, "the pack's tile appears in the list")
            lib.screenshot(shots / "02-argo-list.png")
            page.goto(f"https://argocd.{vm.domain}/applications/argocd/data-science-pack", wait_until="load", timeout=60_000)
            hold(4, "application details while syncing")
            lib.screenshot(shots / "02b-argo-syncing.png")
            wait_until(lambda: vm.argocd_app_healthy("data-science-pack"), timeout=1800, interval=15, why="data-science-pack Healthy/Succeeded")
            mark("pack healthy")
            hold(8, "viewer sees Healthy")
            lib.screenshot(shots / "03-argo-healthy.png")
            ctx.close()
        else:
            mark("watching the pack application")
            term.type("watch -n 5 kubectl -n argocd get application data-science-pack")
            wait_until(lambda: vm.argocd_app_healthy("data-science-pack"), timeout=1800, interval=15, why="data-science-pack Healthy/Succeeded")
            mark("pack healthy")
            hold(8, "viewer sees Healthy")
            lib.screenshot(shots / "03-watch-healthy.png")
            term.key("ctrl+c")
        # the hub answers only once its pod is up; make sure before the users arrive
        wait_until(lambda: vm.out(f"curl -sk -o /dev/null -w '%{{http_code}}' https://hub.{vm.domain}/hub/login") in ("200", "302"),
                   timeout=600, interval=10, why="hub to answer")

        # 3 + 4. User A (in team-a) on the left, user B (not) on the right.
        half = (lib.W - 3 * lib.EDGE) // 2
        mark("analyst-a signs in")
        a = lib.browser(p, "analyst-a", lib.EDGE, lib.EDGE, half, lib.H - 2 * lib.EDGE)
        pa = a.pages[0] if a.pages else a.new_page()
        # The platform's home page first: the Launchpad now lists the pack as a service.
        pa.goto(f"https://{vm.domain}/", wait_until="load", timeout=60_000)
        hold(2)
        lib.keycloak_login(pa, "analyst-a", "demo-analyst-a-pw")
        pa.wait_for_load_state("networkidle", timeout=60_000)
        hold(6, "launchpad lists the pack")
        lib.screenshot(shots / "04-a-launchpad.png")
        # The pack at its own address, under the same sign-in (no second password prompt).
        pa.goto(HUB, wait_until="load", timeout=60_000)
        hold(2)
        if pa.query_selector("text=Sign in with Keycloak"):
            pa.click("text=Sign in with Keycloak")
        if pa.query_selector("#username"):
            lib.keycloak_login(pa, "analyst-a", "demo-analyst-a-pw")
        pa.wait_for_load_state("networkidle", timeout=60_000)
        hold(4, "analyst-a: profile list with Large Instance")
        lib.screenshot(shots / "05-a-profiles.png")

        mark("analyst-b signs in")
        b = lib.browser(p, "analyst-b", 2 * lib.EDGE + half, lib.EDGE, half, lib.H - 2 * lib.EDGE)
        pb = b.pages[0] if b.pages else b.new_page()
        pb.goto(HUB, wait_until="load", timeout=60_000)
        hold(3)
        if pb.query_selector("text=Sign in with Keycloak"):
            pb.click("text=Sign in with Keycloak")
        if pb.query_selector("#username"):
            lib.keycloak_login(pb, "analyst-b", "demo-analyst-b-pw")
        pb.wait_for_load_state("networkidle", timeout=60_000)
        mark("side by side")
        hold(10, "side by side: Large Instance only on the left")
        lib.screenshot(shots / "06-side-by-side.png")

        # 5. Same sign-in, its own address: the secure-connection panel on one window.
        if a.wid:
            lib.site_info(a.wid)
            hold(5, "connection is secure")
            lib.screenshot(shots / "07-site-info.png")
            x("key", "Escape")
        hold(3, "closing shot")
        b.close(); a.close()
    mark("end")
finally:
    if rec:
        rec.stop()
    term.stop()
    display.stop()
