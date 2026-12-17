# Demo recordings (Tradewinds video)

Two raw, uncut screen recordings of the benchmark's Nebari arm, performed on
camera instead of by the harness. They are the evidence behind the video's
narration ("one configuration file, about twenty minutes, unattended; a few
more lines add a pack; access follows group membership"), so everything on
screen is real software on a fresh VM, in one continuous take with a clock in
the frame. Requested by Daina Bouquin on 2026-12-16 for the five-minute
Tradewinds video; the editors speed each clip up to about 15 seconds.

| Clip | What the viewer sees | Real time |
|---|---|---|
| A | The NIC config file in an editor; `nic deploy`; the Argo CD applications going Healthy with nobody typing; sign-in through Keycloak to the platform home page; the browser's "Connection is secure" panel and certificate | ~12 min |
| B | The pack's Application file with one profile limited to `team-a` (`access: yaml`, `groups: [team-a]`); commit and push; Argo CD syncing it to Healthy; `analyst-a` (in team-a) and `analyst-b` (not) side by side at the JupyterHub profile picker, with "Large Instance" only on the left | ~10 min |
| C | (second comparison) From "platform up": the artifact-keeper pack's secrets, its Application file, commit; Argo CD syncing it; `alice` signing in to the registry console through Keycloak as an administrator | ~7 min |
| D | (second comparison) The same registry by hand on the like-for-like platform: Keycloak client, secrets, a longer Application file, commit, the sync, the PyPI index created through the API; the same sign-in | ~7 min |

## How it is made

Same host, same VM tooling, same runbook as a benchmark run. The difference is
who performs the steps: the harness's `steprun.py` runs the runbook up to the
step before the camera starts, then a driver script performs the remaining
steps through a real terminal and a real browser on a virtual display, at a
human pace, while ffmpeg records the display.

```
demo/record.sh --arm nebari-fixed2 --name take3   all three steps below, logged to demo/out/record-take3.log
demo/prepare.sh --arm nebari-fixed2 --name take3  fresh VM, k3s baseline, runbook up to write-nebari-config
demo/clip_a.py  --name take3       record clip A (the deploy)             -> demo/out/clip-a-<utc>.mp4 + .times
demo/clip_b.py  --name take3       record clip B (the pack) on that VM    -> demo/out/clip-b-<utc>.mp4 + .times
infra/vm.sh destroy <vm>           when done (the VM name is in demo/state/take3/env)
```

**Which NIC is on camera.** The delivered clips (take 3, 2026-12-17) run
`arms/nebari-fixed2`: NIC v0.19.0 plus two fixes that are open upstream,
[PR #827](https://github.com/nebari-dev/nebari-infrastructure-core/pull/827)
(Argo CD gets the Git host key, benchmark problem #1) and
[#513](https://github.com/nebari-dev/nebari-infrastructure-core/issues/513)
(Argo CD server-side diff, benchmark problem #9). The first removes the
manual host-key command after `nic deploy`; the second removes the
permanent `OutOfSync` rows on `gateway-config`, `httproutes` and every
pack. Nothing else differs from the release: the binary is built from the
v0.19.0 tag with those two changes cherry-picked (`nic version` on camera
prints `v0.19.0-3-g8da2696`). `--arm nebari` records stock v0.19.0 with
the host-key step on camera and the OutOfSync rows visible, as take 2 did.

- **Display**: `Xvfb :99` at 1920x1080, `openbox` with window decorations off.
- **Terminal**: `alacritty` (JetBrains Mono 20 pt, `files/alacritty.toml`) running `tmux`
  (`files/tmux.conf`: nothing in the status bar but a UTC clock) running `ssh bench@<vm>`.
  The driver types with `xdotool type` at about 14 characters per second.
- **Browser**: Playwright's Chromium, headed, `--force-device-scale-factor 1.3` so the
  address bar is readable at 1080p. Playwright supplies the mouse and keyboard; the
  pages, the Keycloak sign-in and the hub are the real ones on the VM.
- **Recorder**: `ffmpeg -f x11grab` at 30 fps, H.264 CRF 18, from before the first
  keystroke to after the last hold. The `.times` file next to each mp4 has the UTC start
  and end plus a timestamp for each scene ("nic deploy started", "platform healthy", ...)
  for the editors' real-time label. The driver also writes an 8-frame contact sheet
  (`*.sheet.png`) to check readability.
- **Waiting**: the driver never guesses. It polls the cluster over a side SSH connection
  (the same `Healthy/Succeeded` test as the runbook's wait steps) and moves on when the
  thing on screen has actually happened.

Host needs: the benchmark's requirements plus `ffmpeg xvfb openbox xdotool alacritty
fonts-jetbrains-mono libnss3-tools x11-utils x11-xserver-utils` and, in a Python
with `playwright` installed, `playwright install chromium`.

## What is not on camera, and why

- **The runbook steps before the config file** (install `nic`, deploy key, Git repository,
  Git host key) run through `steprun.py` in `prepare.sh`. The clip starts at the file.
- **Demo-only cosmetics** in `prepare.sh`: hostname `demo`, `vim` with syntax colours, a
  prompt without IPs. None of it changes what gets deployed.
- **The Argo CD host-key workaround** (benchmark problem #1) exists only for stock
  v0.19.0 with a self-hosted SSH Git repository. With `--arm nebari` it is on camera as
  one command (`./fix-argocd-host-key.sh`, written by `prepare.sh` from the runbook
  step's exact commands) right after `nic deploy`. With `--arm nebari-fixed2` (the
  delivered take) the step does not exist and the rollout is unattended from
  `nic deploy` to Healthy.
- **Demo users** (`team-a`; `analyst-a` in it; `analyst-b` not) are created over the side
  SSH connection with `kcadm`, the runbook's UI-equivalent for the Keycloak console, while
  the terminal shows the applications becoming Healthy. Passwords are `demo-<user>-pw`.
- **TLS trust**: the runbook uses `certificate.type: selfsigned`, so NIC mints a root CA.
  The driver exports it (`nebari-root-ca` in cert-manager, the same export as the
  acceptance check's E1) and adds it to the recording browser's NSS store before any
  browser scene. The secure-connection panel is therefore genuine, but the issuer is the
  cluster's own CA, not a public one. The narration should say "encryption", not
  "public certificate".
- **Argo CD's Keycloak sign-in** (clip B's sync scene) needs benchmark problem #6 fixed:
  argocd-server cannot verify Keycloak's certificate from the cluster's own CA. The fix is
  configuration, not a bypass: the driver puts the cluster CA into `rootCA` inside Argo CD's
  `oidc.config` and restarts argocd-server, off camera, before clip B
  (`lib.VM.fix_argocd_oidc_ca`). A `platform-admin` demo user in the `argocd-admins`
  group NIC creates then signs in through Keycloak like everyone else. `--argo terminal`
  shows the sync as a `kubectl get application` watch instead and needs no fix.
- **The JupyterLab image** is pre-pulled in the background by `prepare.sh` so a Start
  click would not stall on a multi-gigabyte pull. Neither clip needs to start a server:
  the profile picker is the evidence.

## Differences from the benchmark run

- Clip B's pack Application (`files/data-science-pack.yaml`) does not carry the
  benchmark's `allow_all = False` override: both demo users must reach the hub so the
  viewer sees the shorter list for `analyst-b`. Instead it restates the chart's two
  profiles and adds a third, `large-instance`, with `access: yaml` and `groups: [team-a]`
  (per-profile gating from data-science-pack
  [PR #101](https://github.com/nebari-dev/nebari-data-science-pack/pull/101), in chart
  0.1.7). The on-screen label is therefore "one option limited to one group", not "a pack
  limited to one group".
- Timings are not benchmark results. Clip A covers the platform only (`nic deploy` plus
  the foundational applications, about 12 minutes); the pack in clip B adds about 8. The
  benchmark's 18.7 min median is the two together.

## Clips C and D: one pack against the same software by hand

The second comparison ([README, "Second workload"](../README.md#second-workload-an-artifact-registry-2026-12-17))
on camera: the Artifact Keeper registry delivered as a Nebari pack
(arm `nebari-ak`, clip C) and the same software wired by hand on the
like-for-like platform (arm `diy-full-ak`, clip D). Both clips start at the
same line, "platform up, users exist", and end with alice signed in to the
registry console through Keycloak as an administrator. The clock in the
status bar is the stopwatch; the `.times` file has a mark per runbook step.

```bash
demo/prepare.sh  --arm nebari-ak-fixed2 --name c2 --until clone-gitops-repo   # ~20 min, off camera
demo/clip_pack.py --arm nebari-ak-fixed2 --name c2                            # the pack: 3 steps + 1 wait
demo/prepare.sh  --arm diy-full-ak --name d2 --until create-group-and-users   # ~12 min, off camera
demo/clip_pack.py --arm diy-full-ak --name d2                                 # by hand: 6 steps + 1 wait
```

`nebari-ak-fixed2` is the `nebari-ak` runbook on the same patched NIC build as
clip A (see "Which NIC is on camera" above), so there is no host-key step and
no OutOfSync row. The by-hand Application carries Argo CD's per-app
`ServerSideDiff=true` annotation for the same reason; on a stock Argo CD that
is something the person doing it by hand has to know. `--arm nebari-ak` and
the runbook without the annotation are what the benchmark numbers measured.

What the camera shows is the runbook itself (`arms/<arm>/steps.yaml`), step
by step from the first capability step: the driver types each command step's
script into the real shell on the VM (a `ui` step is typed as its scripted
equivalent, which understates the by-hand side: a person would be clicking
through the Keycloak admin console), opens each authored file in vim and
pages through it, and shows each wait as a kubectl watch until the runbook's
own wait condition holds. Nothing is skipped or shortened on either side.

Off camera, for both arms: the platform (everything before the first
capability step, including the Nebari host-key workaround), the users and the
group, the authored files written to disk so the editor scene can show them,
and the cluster CA trusted in the recording browser. The pack is served to
the VM from the benchmark host (`AK_PACK_REPO`) until it is published.
