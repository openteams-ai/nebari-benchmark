#!/usr/bin/env python3
"""Clip A: one configuration file stands up the platform.

One continuous recording: the config file in an editor, `nic deploy`, the
unattended rollout watched in the terminal, then a browser sign-in through
Keycloak to the platform's home page with the secure-connection panel shown.

    demo/clip_a.py --name demo [--no-record]

Prerequisite: demo/prepare.sh --name demo (VM at the point before nic deploy).
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

import lib
from lib import hold, log, wait_until, x

ap = argparse.ArgumentParser()
ap.add_argument("--name", default="demo")
ap.add_argument("--no-record", action="store_true")
ap.add_argument("--from", dest="start", choices=["config", "fix", "watch", "browser"], default="config",
                help="development: resume at this scene on a VM where the earlier ones already ran")
args = ap.parse_args()
SCENES = ["config", "fix", "watch", "browser"]
def scene(name: str) -> bool:
    return SCENES.index(name) >= SCENES.index(args.start)

env = lib.load_env(args.name)
vm = lib.VM(env)
state = lib.DEMO / "state" / args.name
shots = lib.OUT / f"clip-a-{args.name}-shots"
shots.mkdir(parents=True, exist_ok=True)

display = lib.Display().start()
term = lib.Terminal(vm.ssh_cmd()).start()
rec = None if args.no_record else lib.Recorder("clip-a").start()
mark = rec.mark if rec else log

try:
    hold(3, "opening shot: empty prompt")

    if scene("config"):
        # 1. The configuration file
        mark("config file opened")
        term.type("vim ~/nebari-config.yaml")
        hold(9, "viewer reads the config file")
        lib.screenshot(shots / "01-config.png")
        term.type(":q", pause_before=0.3)
        hold(1.5)

        # 2. The deploy command
        term.type('export GIT_SSH_KEY="$(cat ~/.ssh/nebari-gitops)"')
        hold(1)
        mark("nic deploy started")
        term.type("nic deploy -f ~/nebari-config.yaml")
        hold(10)
        wait_until(lambda: not vm.running("nic deploy"), timeout=1800, interval=10, why="nic deploy to return")
        mark("nic deploy returned")
        lib.screenshot(shots / "02-deploy-done.png")
        hold(6, "viewer reads the deploy summary")

    if scene("fix") and env["ARM"] == "nebari":
        # 2b. Stock v0.19.0 needs the Argo CD host-key workaround (benchmark problem #1).
        mark("argocd host-key workaround")
        term.type("./fix-argocd-host-key.sh")
        hold(5)
        wait_until(lambda: not vm.running("bash ./fix-argocd-host-key"), timeout=600, interval=5, why="host-key fix to finish")
        hold(2)

    if scene("watch"):
        # 3. The unattended run
        mark("watching argocd applications")
        term.type("watch -n 5 kubectl -n argocd get applications")
        wait_until(vm.argocd_all_healthy, timeout=1800, interval=15, why="every Argo CD application Healthy/Succeeded")
        mark("platform healthy")
        lib.screenshot(shots / "03-healthy.png")
        # Demo users (side channel, same kcadm path as the runbook's UI-equivalent step).
        vm.create_demo_users()
        log("created team-a, analyst-a (in), analyst-b (out)")
        hold(8, "viewer sees everything Healthy")
        term.key("ctrl+c")
        hold(1.5)

    if scene("browser"):
        # 4. The result: sign in through Keycloak, land on the platform home page.
        if args.start == "browser":
            vm.create_demo_users()
        ca = vm.export_ca(state / "ca.crt")
        lib.trust_ca(ca)
        mark("browser opened")
        with sync_playwright() as p:
            ctx = lib.browser(p, "analyst-a", lib.EDGE, lib.EDGE, lib.W - 2 * lib.EDGE, lib.H - 2 * lib.EDGE)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(f"https://{vm.domain}/", wait_until="load", timeout=60_000)
            hold(3, "landing / sign-in page")
            lib.screenshot(shots / "04-root.png")
            if not page.query_selector("#username"):
                # a landing page with a sign-in link rather than a straight redirect
                for sel in ("text=Sign in", "text=Log in", "text=Login", "a[href*='login']", "a[href*='auth']"):
                    el = page.query_selector(sel)
                    if el:
                        el.click()
                        break
            lib.keycloak_login(page, "analyst-a", "demo-analyst-a-pw")
            page.wait_for_load_state("networkidle", timeout=60_000)
            mark("signed in, home page")
            hold(5, "home page with tools listed")
            lib.screenshot(shots / "05-home.png")
            lib.site_info(ctx.wid)
            hold(5, "connection is secure")
            lib.screenshot(shots / "06-site-info.png")
            lib.connection_panel(lib.EDGE, lib.EDGE, shots)
            hold(6, "certificate viewer")
            lib.screenshot(shots / "07-cert.png")
            x("key", "Escape"); time.sleep(0.3); x("key", "Escape")
            hold(3, "closing shot")
            ctx.close()
        mark("end")
finally:
    if rec:
        rec.stop()
    term.stop()
    display.stop()
