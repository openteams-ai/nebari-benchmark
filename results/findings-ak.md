# Findings, second workload: an artifact registry (2026-12-17)

Same host, VM size and baseline as [`findings.md`](findings.md). Arms
`nebari-ak` and `diy-full-ak` reach the end state in
[`spec/end-state-ak.md`](../spec/end-state-ak.md): Artifact Keeper (the
registry core: backend, console, Postgres) at `artifacts.<domain>` over the
cluster CA, sign-in through Keycloak, group `team-a` as administrators, a
PyPI pull-through index. Checks E1-E7 in `acceptance/check_ak.py`.

The platform half of each arm is the first workload's runbook unchanged
(`nebari`: NIC v0.19.0; `diy-full`: the same components by hand), so the
comparison that matters here is the **capability half**: what it takes to
add the registry once the platform is up. The pack
(`nebari-dev/artifact-keeper-pack`, chart 0.2.0 as built on the
`bump-upstream-1.9.55` branch, served to the VM by the benchmark host) against
the published upstream chart 1.9.55 wired by hand.

## Capability steps only (after "platform up, users exist")

| Metric | Pack on Nebari | By hand on the like-for-like platform |
|---|---|---|
| Operator steps | **3** (secrets, one Application file, commit) | 6 (Keycloak client, secrets incl. the client secret copy, one Application file, commit, create the PyPI index) |
| Security steps | 3 | 5 |
| Config lines written | 51 | 61 |
| Things the operator has to know | the pack's values: hostname, `sso.enabled`, the admin group | the registry's OIDC environment, its CA trust knob, its SSRF allow-list, the Gateway API route block, which Secret keys the chart reads, the admin API call that creates a repository |
| Unattended wait after the commit, median (range), N=3 | 5.8 min (3.8-7.4) | 5.1 min (3.4-7.4) |

Whole-arm totals (platform + capability, from `results/aggregate.py`):
nebari-ak 12 steps / 10 security / 2 files / 68 lines; diy-full-ak 22 / 18 /
7 / 383. The platform half carries the ratio seen in the first workload.

Timing over N=3 passing runs per arm (each pair run concurrently on the
host; no failed attempts): whole arm, median 19.7 min (18.0-27.2) against
11.5 min (9.4-13.9); the capability half, median 5.9 min (3.8-7.4) against
5.6 min (3.6-7.7). After the commit both sides wait the same way: Argo CD's
Git poll (up to 3 min), then the image pulls. The spread on both sides is
mostly where in the poll interval the commit lands. On the Nebari side the
operator's reconcile (certificate, listener, Keycloak client), the backend
waiting for the operator-written SSO Secret, and the pack's PostSync hook
that seeds nine repositories add a little; by hand, the one PyPI index is a
2-second API call after the wait. The first Nebari run (27.2 min, 13 min of
it the platform wait) ran with three VMs busy on the host and the pack's
dev.3 build; runs 2 and 3 used dev.4 and the leaner Application in the
runbook today.

Note (2026-12-17, after the runs): the by-hand Application in
`arms/diy-full-ak/steps.yaml` now carries Argo CD's per-app
`ServerSideDiff=true` annotation (two lines, so 63 config lines on a rerun),
because on a stock Argo CD the upstream chart's HTTPRoute and StatefulSet
otherwise sit OutOfSync forever (README problem #9). The numbers above were
measured without it. The Nebari side needs nothing once NIC ships the
controller-wide setting (NIC #513).

## What the pack does that the by-hand side writes out

- The Keycloak client: provisioned by the operator (`provisionClient`), its
  credentials delivered as a Secret. By hand: `kcadm` client creation with
  the redirect URI and the groups scope, then copying the client secret into
  a Kubernetes Secret.
- Routing and TLS on one hostname: the NebariApp owns the listener and the
  certificate; the pack's HTTPRoute carries the 40 backend paths. By hand:
  the upstream chart's `httpRoute` block pointed at the platform's Gateway.
- CA trust and the SSO environment: pack defaults (`CUSTOM_CA_CERT_PATH`
  from the trust bundle, `OIDC_*` from the operator Secret). By hand: the
  trust-bundle mount, `CUSTOM_CA_CERT_PATH`, six `OIDC_*` variables and
  the client secret reference, all in the Application.
- The repositories: the pack seeds PyPI, conda and HuggingFace
  proxy/hosted/virtual sets after install. By hand: one API call for the one
  index the end state needs (lean), or nine for parity.
- The landing-page entry: pack only; not required by the end state.

Both sides still write: the namespace and three credentials (admin password,
JWT secret, database password), the slim-down toggles for the 16 GiB VM, the
SSRF allow-list for a Keycloak on a private address, and `OIDC_ADMIN_GROUP`.

## Problems found on the Nebari side

Both in nebari-operator v0.2.0, both worked around in the pack rather than
in the runbook, so neither is counted against Nebari here:

1. Two NebariApps cannot share a hostname, and the condition message's
   suggested fix (`routing.tls.enabled=false`) routes over plain HTTP.
   [Write-up](../docs/nebari-operator-one-hostname.md). The pack went from
   two NebariApps to one plus a hand-written HTTPRoute on the operator's
   listener.
2. The operator's group-membership mapper emits full group paths
   (`/team-a`); the pack's documentation said the opposite. Fixed in the
   pack; `OIDC_ADMIN_GROUP` must be the full path.

What the pack needed before it could be used at all (the "love"): the
upstream chart pinned at 1.9.7 (backend 1.7.1, no OIDC env bootstrap) against
1.9.55 today; no release workflow, so it was not in the Nebari Helm
repository; the two-NebariApp layout above; CA trust left to the deployer;
the route list missing 22 of the backend's 36 package-format prefixes
(including `/huggingface`, which its own README documents).

## Caveats

- N=3 per arm, all passing. The step and line counts are properties of the
  runbooks and do not change with repetition; run 1 of nebari-ak executed an
  earlier version of the Application (85 lines, the SSO Secret entries
  restated) before the pack made them defaults.
- Both runbooks were written with hindsight on the same day, by the same
  person, after a dry run on a live cluster; the by-hand arm benefits from
  everything learnt on the Nebari side (the full-path group claim, the CA
  trust knob, the SSRF allow-list).
- The by-hand arm creates one PyPI index where the pack seeds nine
  repositories; the end state asks for one.
- Both arms run the registry core only; the full stack (scanners, SBOM
  analysis, search) is identical on both sides and switched off.
