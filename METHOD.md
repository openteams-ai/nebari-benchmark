# Method

Goal: measure the operator effort to go from a bare Kubernetes cluster to the
end state in `spec/end-state.md`, with Nebari (NIC) and by hand, in a way
anyone can rerun.

## Arms

- **nebari**: NIC (pinned version) with the `existing` cluster provider, plus
  one software pack.
- **diy**: upstream open-source components installed and wired together by
  hand (Helm, cert-manager, Envoy Gateway, Keycloak, Zero to JupyterHub).

Each arm is one runbook, `arms/<arm>/steps.yaml`. The runbook is the complete
list of what an operator does, written as data.

## What counts as a step

One step is one discrete operator action:

| kind | counts? | example |
|------|---------|---------|
| `command` | yes | run `helm install ...` |
| `edit` | yes | write or change one file (lines are counted too) |
| `ui` | yes | a console action, e.g. "create group in Keycloak admin". The runbook carries a scripted equivalent so it is reproducible, but it counts as one human action |
| `decision` | yes | a choice the operator must research and make, e.g. "pick an ingress controller". No automation; recorded for honesty |
| `wait` | no | waiting for rollout or sync. Timed, but not an action |
| `verify` | no | checks the operator would run. Timed, not counted |

Each counted step also carries `security: true/false`, by one rule applied
to both arms: a step is a security step if any part of it

- creates, stores or grants a credential, key or trust (passwords, deploy
  keys, host keys, CAs, OIDC client secrets), or
- installs a component whose purpose is TLS, identity or authorization
  (cert-manager, Keycloak), or
- writes or applies configuration for TLS, identity, authorization or
  network isolation (an "apply" step inherits the tag of what it applies).

A step that only routes traffic or installs a general tool is not tagged.
The rule was tightened after an independent audit found the first tagging
favored Nebari; see results/findings.md.

## Metrics

| Metric | Source |
|--------|--------|
| Operator steps (total, security) | count of counted steps in `steps.yaml` |
| Config authored (files, lines) | the `edit` steps' content, non-blank, non-comment lines |
| Distinct components the operator integrates | `components:` list in each runbook |
| Execution wall-clock | the runner's timestamps, start of step 1 to acceptance pass |
| Hands-on time | a separate timed human run using `harness/step` (start/done per step) |
| Development attempts | every run is kept in `runs/`, failures included. The number of failed attempts while writing each runbook is reported as a measure of how hard it was to get right |

Execution wall-clock is not the headline number: image pulls and the cluster
dominate it on both sides. Steps, security steps, config lines and hands-on
time are the headline numbers.

## Controls

- Every run starts from a fresh VM built from the locked image. The VM is
  destroyed afterwards. Only the evidence directory is kept.
- Both arms run on the same host, same VM size, same versions file.
- Cold image pulls on every run (no registry cache), for both arms.
- Host load is sampled every 10 s during each run and stored with the run, so
  contention from other work on the host is visible.
- N >= 3 passing runs per arm. Report median and range.

## Fairness

- The by-hand runbook is written to represent a competent platform engineer
  following upstream documentation, not a strawman. It must be reviewed by
  someone who does not work on Nebari before results are published.
- The by-hand runbook is written with hindsight (known pitfalls already
  avoided), which undercounts real-world effort. We report that as a known
  bias in Nebari's disfavor rather than inflate the by-hand side.
- Nebari extras beyond the required end state are never counted.

## Evidence per run (`runs/<run-id>/`)

`meta.json` (host, VM, versions, image hash), `steps.jsonl` (one record per
step: start, end, rc, counted, security), `authored/` (every file written),
`output/` (stdout/stderr per step), `acceptance.json`, `cluster/` (final
`helm list`, images with digests, resources), `hostload.csv`.
