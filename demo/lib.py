"""Shared pieces for the Tradewinds clip drivers.

Everything on screen is real: a terminal (alacritty + tmux) with an SSH session
into the demo VM, and a real Chromium (Playwright's build, headed) on a virtual
X display. The driver only supplies keystrokes and mouse, at a human pace, and
polls the cluster over a side SSH connection to know when to move on. ffmpeg
records the display from before the first keystroke to after the last hold.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shlex
import shutil
import signal
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "demo"
OUT = DEMO / "out"
DISPLAY = os.environ.get("DEMO_DISPLAY", ":99")
W, H, EDGE = 1920, 1080, 18
CPS = 14  # typing speed, characters per second


def log(msg: str) -> None:
    print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def utc() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_env(name: str) -> dict[str, str]:
    p = DEMO / "state" / name / "env"
    if not p.exists():
        sys.exit(f"no demo state {p}; run demo/prepare.sh --name {name}")
    return dict(l.split("=", 1) for l in p.read_text().splitlines() if "=" in l)


def authored_lines(text: str) -> int:
    """Non-blank, non-comment lines, the benchmark's config-lines metric (harness/steprun.py)."""
    return sum(1 for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#"))


def hold(seconds: float, why: str = "") -> None:
    if why:
        log(f"hold {seconds:.0f}s: {why}")
    time.sleep(seconds)


def wait_until(fn, timeout: float, interval: float, why: str):
    """Poll fn() until it returns a truthy value. Raises on timeout."""
    log(f"waiting for {why} (up to {timeout/60:.0f} min)")
    t0 = time.monotonic()
    while True:
        v = fn()
        if v:
            log(f"{why}: ok after {time.monotonic()-t0:.0f}s")
            return v
        if time.monotonic() - t0 > timeout:
            raise TimeoutError(why)
        time.sleep(interval)


class VM:
    """Side channel into the demo VM. Not what the camera sees."""

    def __init__(self, env: dict[str, str]):
        self.env = env
        self.ip, self.key, self.domain = env["IP"], env["KEY"], env["DOMAIN"]
        self.base = ["ssh", "-i", self.key, "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=no",
                     "-o", "UserKnownHostsFile=/dev/null", "-o", "LogLevel=ERROR", f"bench@{self.ip}"]

    def ssh_cmd(self) -> str:
        """The interactive command the on-camera terminal runs."""
        return shlex.join(self.base)

    def run(self, script: str, check: bool = True, stdin: str | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(self.base + ["bash -c " + shlex.quote("set -euo pipefail\n" + script)],
                              input=stdin, capture_output=True, text=True, check=check)

    def out(self, script: str) -> str:
        return self.run(script, check=False).stdout.strip()

    def running(self, pattern: str) -> bool:
        """Is a process whose command line STARTS with pattern running? (anchored, so this
        side-channel's own `bash -c ...` wrapper never matches its argument)"""
        return self.out(f"pgrep -u bench -f {shlex.quote('^' + pattern)} >/dev/null && echo yes || true") == "yes"

    def argocd_all_healthy(self) -> bool:
        q = ("kubectl -n argocd get applications.argoproj.io -o jsonpath="
             "'{range .items[*]}{.metadata.name}={.status.health.status}/{.status.operationState.phase}{\"\\n\"}{end}' 2>/dev/null")
        rows = [r for r in self.out(q).splitlines() if r]
        bad = [r for r in rows if not r.endswith("=Healthy/Succeeded")]
        return bool(rows) and not bad

    def argocd_app_healthy(self, app: str) -> bool:
        s = self.out(f"kubectl -n argocd get application {app} -o jsonpath='{{.status.health.status}}/{{.status.operationState.phase}}' 2>/dev/null")
        return s == "Healthy/Succeeded"

    def export_ca(self, dest: Path) -> Path:
        pem = self.out("kubectl -n cert-manager get secret nebari-root-ca -o jsonpath='{.data.ca\\.crt}' | base64 -d")
        if "BEGIN CERTIFICATE" not in pem:
            raise RuntimeError("cluster CA not available yet")
        dest.write_text(pem + "\n")
        return dest

    def create_demo_users(self) -> None:
        """Group team-a; analyst-a in it, analyst-b not. Same kcadm path as the runbook."""
        self.run(r'''
pw=$(nic outputs -f ~/nebari-config.yaml --show-secrets --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["keycloak_admin_password"])')
kc() { kubectl -n keycloak exec sts/keycloak-keycloakx -- /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kcadm.config; }
kc config credentials --server http://localhost:8080 --realm master --user admin --password "$pw"
kc get groups -r nebari -q search=team-a --fields name --format csv --noquotes | grep -qx team-a || kc create groups -r nebari -s name=team-a
gid=$(kc get groups -r nebari -q search=team-a --fields id --format csv --noquotes | head -1)
for u in analyst-a analyst-b platform-admin; do
  kc get users -r nebari -q username=$u --fields username --format csv --noquotes | grep -qx $u || \
    kc create users -r nebari -s username=$u -s enabled=true -s email=$u@example.test -s emailVerified=true -s firstName=${u%-*} -s lastName=${u#*-}
  kc set-password -r nebari --username $u --new-password "demo-$u-pw"
done
uid=$(kc get users -r nebari -q username=analyst-a --fields id --format csv --noquotes | head -1)
kc update users/$uid/groups/$gid -r nebari -s realm=nebari -s userId=$uid -s groupId=$gid -n
# platform-admin into argocd-admins (a group NIC creates) for the Argo CD UI scene in clip B
agid=$(kc get groups -r nebari -q search=argocd-admins --fields id --format csv --noquotes | head -1)
uid=$(kc get users -r nebari -q username=platform-admin --fields id --format csv --noquotes | head -1)
kc update users/$uid/groups/$agid -r nebari -s realm=nebari -s userId=$uid -s groupId=$agid -n
''')

    def fix_argocd_oidc_ca(self) -> None:
        """Benchmark problem #6: argocd-server cannot verify Keycloak's certificate from the
        cluster's own CA. Argo CD takes the CA as `rootCA` inside oidc.config; NIC does not set
        it. Idempotent; restarts argocd-server once."""
        if "rootCA:" in self.out("kubectl -n argocd get cm argocd-cm -o jsonpath='{.data.oidc\\.config}'"):
            return
        self.run(r'''
ca=$(kubectl -n cert-manager get secret nebari-root-ca -o jsonpath="{.data.ca\.crt}" | base64 -d)
cur=$(kubectl -n argocd get cm argocd-cm -o jsonpath="{.data.oidc\.config}")
python3 - "$cur" "$ca" > /tmp/argocd-oidc-ca.json <<PY
import json, sys
cfg, ca = sys.argv[1], sys.argv[2]
cfg = cfg.rstrip("\n") + "\nrootCA: |\n" + "".join("  " + l + "\n" for l in ca.splitlines())
print(json.dumps({"data": {"oidc.config": cfg}}))
PY
kubectl -n argocd patch cm argocd-cm --type merge --patch-file /tmp/argocd-oidc-ca.json
kubectl -n argocd rollout restart deploy/argocd-server
kubectl -n argocd rollout status deploy/argocd-server --timeout=180s
''')
        log("argocd: Keycloak OIDC now trusts the cluster CA (rootCA in oidc.config)")


# --- the display, terminal and recorder -------------------------------------

def x(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["xdotool", *args], env={**os.environ, "DISPLAY": DISPLAY}, capture_output=True, text=True)


class Display:
    def __init__(self):
        self.procs: list[subprocess.Popen] = []

    def start(self) -> "Display":
        env = {**os.environ, "DISPLAY": DISPLAY}
        if not Path(f"/tmp/.X11-unix/X{DISPLAY[1:]}").exists():
            self.procs.append(subprocess.Popen(["Xvfb", DISPLAY, "-screen", "0", f"{W}x{H}x24", "-nolisten", "tcp"],
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            time.sleep(1.5)
        rc = DEMO / "state" / "openbox-rc.xml"
        rc.parent.mkdir(parents=True, exist_ok=True)
        src = Path("/etc/xdg/openbox/rc.xml").read_text()
        src = src.replace("<applications>", '<applications>\n  <application class="*"><decor>no</decor></application>', 1)
        rc.write_text(src)
        self.procs.append(subprocess.Popen(["openbox", "--config-file", str(rc)], env=env,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        time.sleep(0.8)
        subprocess.run(["xsetroot", "-solid", "#0d0f12"], env=env)
        x("mousemove", str(W - 1), str(H - 1))  # park the pointer out of the frame
        return self

    def stop(self) -> None:
        for p in reversed(self.procs):
            p.terminate()


class Terminal:
    """alacritty running tmux running the ssh session. Fills the frame."""

    def __init__(self, ssh_cmd: str):
        self.ssh_cmd = ssh_cmd
        self.proc: subprocess.Popen | None = None
        self.wid = ""

    def start(self) -> "Terminal":
        env = {**os.environ, "DISPLAY": DISPLAY}
        subprocess.run(["tmux", "kill-session", "-t", "demo"], capture_output=True)  # a previous take's session
        cmd = ["alacritty", "--config-file", str(DEMO / "files/alacritty.toml"),
               "-e", "tmux", "-f", str(DEMO / "files/tmux.conf"), "new-session", "-s", "demo", self.ssh_cmd]
        self.proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(40):
            wids = x("search", "--onlyvisible", "--class", "Alacritty").stdout.split()
            if wids:
                break
            if self.proc.poll() is not None:
                raise RuntimeError("alacritty exited at launch (tmux session in use? display down?)")
            time.sleep(0.25)
        else:
            raise RuntimeError("no alacritty window appeared")
        self.wid = wids[0]
        self.fit()
        time.sleep(2.5)  # ssh connects, prompt appears
        return self

    def fit(self, xpos=EDGE, ypos=EDGE, width=W - 2 * EDGE, height=H - 2 * EDGE) -> None:
        x("windowmove", self.wid, str(xpos), str(ypos))
        x("windowsize", self.wid, str(width), str(height))
        x("windowactivate", "--sync", self.wid)

    def focus(self) -> None:
        x("windowactivate", "--sync", self.wid)

    def type(self, text: str, enter: bool = True, cps: int = CPS, pause_before: float = 1.2) -> None:
        self.focus()
        time.sleep(pause_before)
        x("type", "--delay", str(int(1000 / cps)), text)
        if enter:
            time.sleep(0.35)
            x("key", "Return")
        log(f"typed: {text}")

    def pane(self) -> list[str]:
        """The visible lines of the tmux pane (the terminal on camera)."""
        r = subprocess.run(["tmux", "capture-pane", "-pt", "demo"], capture_output=True, text=True)
        return r.stdout.splitlines()

    def rows(self) -> int:
        r = subprocess.run(["tmux", "display", "-pt", "demo", "#{pane_height}"], capture_output=True, text=True)
        return int(r.stdout.strip() or 40)

    def wait_prompt(self, timeout: float = 600, why: str = "the command to return") -> None:
        """Waits until the shell prompt is back on the last non-empty line."""
        prompt = re.compile(r"^\S+@\S+:.*\$ ?$")
        def back():
            lines = [ln for ln in self.pane() if ln.strip()]
            return bool(lines) and bool(prompt.match(lines[-1]))
        wait_until(back, timeout, 1, why)

    def key(self, *keys: str) -> None:
        self.focus()
        for k in keys:
            x("key", k)
            time.sleep(0.25)

    def stop(self) -> None:
        subprocess.run(["tmux", "kill-session", "-t", "demo"], capture_output=True)
        if self.proc:
            self.proc.terminate()


class Recorder:
    def __init__(self, name: str):
        OUT.mkdir(exist_ok=True)
        self.stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.mp4 = OUT / f"{name}-{self.stamp}.mp4"
        self.times = OUT / f"{name}-{self.stamp}.times"
        self.proc: subprocess.Popen | None = None

    def start(self) -> "Recorder":
        self.proc = subprocess.Popen(
            ["ffmpeg", "-loglevel", "error", "-f", "x11grab", "-framerate", "30", "-video_size", f"{W}x{H}",
             "-i", DISPLAY, "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
             "-movflags", "+faststart", str(self.mp4)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.started = utc()
        self.times.write_text(f"file: {self.mp4.name}\nstart: {self.started}\n")
        log(f"recording -> {self.mp4}")
        return self

    def mark(self, what: str) -> None:
        with self.times.open("a") as fh:
            fh.write(f"  {utc()}  {what}\n")
        log(f"mark: {what}")

    def stop(self) -> None:
        if not self.proc:
            return
        self.proc.stdin.write(b"q")
        self.proc.stdin.flush()
        self.proc.wait(timeout=60)
        with self.times.open("a") as fh:
            fh.write(f"end: {utc()}\n")
        log(f"recorded {self.mp4} ({self.started} .. {utc()})")
        self.sheet()

    def sheet(self) -> Path:
        """8 frames from the final mp4, tiled 4x2, to check readability."""
        png = self.mp4.with_suffix(".sheet.png")
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(self.mp4)],
                                   capture_output=True, text=True).stdout.strip() or 0)
        step = max(dur / 8, 1)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(self.mp4),
                        "-vf", f"fps=1/{step},scale=960:-1,tile=4x2", "-frames:v", "1", str(png)])
        return png


def screenshot(path: Path) -> Path:
    """One frame of the display right now (driver-side check, not the recording)."""
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab", "-video_size", f"{W}x{H}", "-i", DISPLAY,
                    "-frames:v", "1", str(path)])
    return path


# --- browser ------------------------------------------------------------------

def trust_ca(ca: Path, nick: str = "nebari-demo-ca") -> None:
    """Add the cluster's root CA to the NSS db Chromium reads, so the padlock is real."""
    db = Path.home() / ".pki/nssdb"
    if not db.exists():
        db.mkdir(parents=True)
        subprocess.run(["certutil", "-d", f"sql:{db}", "-N", "--empty-password"], check=True)
    subprocess.run(["certutil", "-d", f"sql:{db}", "-D", "-n", nick], capture_output=True)
    subprocess.run(["certutil", "-d", f"sql:{db}", "-A", "-t", "C,,", "-n", nick, "-i", str(ca)], check=True)
    log(f"trusted {ca} as {nick}")


def browser(p, profile: str, xpos: int, ypos: int, width: int, height: int, scale: float = 1.3):
    """A real, headed Chromium window at that place on the display."""
    user_dir = DEMO / "state" / "chromium" / profile
    if user_dir.exists():
        shutil.rmtree(user_dir)
    # No "Save password?" bubble over the page.
    prefs = user_dir / "Default" / "Preferences"
    prefs.parent.mkdir(parents=True)
    prefs.write_text(json.dumps({"credentials_enable_service": False, "credentials_enable_autosignin": False,
                                 "profile": {"password_manager_enabled": False, "default_content_setting_values": {"notifications": 2}}}))
    before = set(x("search", "--onlyvisible", "--class", "chromium").stdout.split())
    ctx = p.chromium.launch_persistent_context(
        str(user_dir), headless=False, no_viewport=True, env={**os.environ, "DISPLAY": DISPLAY},
        ignore_default_args=["--enable-automation"],
        args=[f"--window-position={xpos},{ypos}", f"--window-size={int(width/scale)},{int(height/scale)}",
              f"--force-device-scale-factor={scale}", "--no-first-run", "--disable-infobars", "--password-store=basic",
              "--disable-session-crashed-bubble", "--hide-crash-restore-bubble"])
    time.sleep(1.5)
    # Chromium sizes in device-independent px; pin the real X window to the frame.
    new = [w for w in x("search", "--onlyvisible", "--class", "chromium").stdout.split() if w not in before]
    for wid in new:
        x("windowmove", wid, str(xpos), str(ypos))
        x("windowsize", wid, str(width), str(height))
    ctx.wid = new[0] if new else ""
    x("mousemove", str(W - 1), str(H - 1))
    return ctx


def keycloak_login(page, user: str, password: str) -> None:
    page.wait_for_selector("#username", timeout=60_000)
    hold(1.5)
    page.fill("#username", user)
    hold(0.8)
    page.fill("#password", password)
    hold(0.8)
    page.click("#kc-login")
    log(f"signed in as {user}")


def click_at(xpos: int, ypos: int) -> None:
    """A real mouse click at display coordinates (the pointer is visible in the frame)."""
    x("mousemove", "--sync", str(xpos), str(ypos))
    time.sleep(0.6)
    x("click", "1")


def site_info(wid: str) -> None:
    """Open Chromium's page-info bubble with the keyboard: focus the omnibox, Shift+Tab to the
    site-information button, Enter. Shows 'Connection is secure'."""
    x("windowactivate", "--sync", wid)
    time.sleep(0.5)
    x("key", "ctrl+l")
    time.sleep(0.4)
    x("key", "shift+Tab")
    time.sleep(0.4)
    x("key", "Return")


def connection_panel(win_x: int, win_y: int, shots=None) -> None:
    """From the open page-info bubble: click 'Connection is secure', then 'Certificate is valid'.
    Row positions are fixed by the bubble's anchor (the site-info icon) at scale 1.3; verified
    against frames of this Chromium build."""
    click_at(win_x + 322, win_y + 203)      # Connection is secure
    hold(4, "connection is secure: details")
    if shots:
        screenshot(shots / "06b-secure-details.png")
    click_at(win_x + 307, win_y + 396)      # Certificate details (opens the certificate viewer window)
