# End state (what "done" means)

Both arms start from the same baseline and must reach the same end state. A run
is finished when `acceptance/check.py` passes. Nothing else counts as "done".

## Baseline (identical for both arms, not counted)

- One fresh VM: Ubuntu 24.04 cloud image (pinned in `infra/image.lock`),
  8 vCPU, 16 GiB RAM, 60 GiB disk, NAT network with outbound internet.
- k3s `K3S_VERSION` from `infra/versions.env`, installed with Traefik disabled.
  ServiceLB and the local-path storage class stay on.
- An operator shell inside the VM with `kubectl` access to that cluster. This
  stands in for "a program has been given a Kubernetes cluster", the way JATIC
  was given EKS in COSMOS.

The baseline is installed by the harness before the clock starts. Neither arm
gets credit or blame for it.

## Required end state (minimum, verified by acceptance)

| ID | Requirement | Verified by |
|----|-------------|-------------|
| E1 | Platform served over HTTPS at `*.<VM-IP>.sslip.io`, from a cluster CA the operator can export | TLS handshake against the exported CA |
| E2 | A single sign-on identity provider (OIDC) with users `alice` and `bob` and a group `team-a` that holds only `alice` | Login flow |
| E3 | One software capability (JupyterHub, see below) reachable at its own hostname | HTTP |
| E4 | Unauthenticated requests to E3 are redirected to the identity provider | 302 to IdP |
| E5 | `alice` (in `team-a`) can log in and reach E3 | 200 after login |
| E6 | `bob` (not in `team-a`) is refused at E3 | 403 or an explicit denial page |
| E7 | The whole state is reproducible from files the operator authored (rerunning the runbook on a fresh baseline gives E1–E6 again) | Repeat runs |

**The capability (E3):** JupyterHub. This is the kind of tool programs actually
add: the ATEP/DLC tenants run hubs. On the Nebari arm it's the public
`nebari-data-science-pack`. On the by-hand arm it's the upstream Zero to
JupyterHub chart.

## Deliberately NOT required

Nebari also installs ArgoCD (GitOps), an OpenTelemetry collector, a landing
page and the operator. These are **not** required of the by-hand arm. Keeping
the end state to the minimum makes the comparison conservative: whatever
Nebari adds beyond E1–E7 is listed in the results as "included, not counted"
and is never part of the step or hours deltas.

An optional parity tier (GitOps plus telemetry on the by-hand arm) can be added
later as a separate, separately reported measurement.
