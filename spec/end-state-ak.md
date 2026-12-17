# End state, Artifact Keeper workload (what "done" means)

A second workload for the same comparison: instead of a JupyterHub for one
group, the capability is a **universal artifact registry** (Artifact Keeper)
with single sign-on, where one group administers it and everyone resolves
Python packages through it. Same baseline, same platform; only the
capability steps differ. The arms are `nebari-ak` (NIC + the
artifact-keeper pack) and `diy-full-ak` (the like-for-like by-hand platform
+ the upstream artifact-keeper chart). A run is finished when
`acceptance/check_ak.py` passes.

## Baseline

As in [`end-state.md`](end-state.md): one fresh VM, k3s, an operator shell.

## Required end state (verified by acceptance)

| ID | Requirement | Verified by |
|----|-------------|-------------|
| E1 | Platform served over HTTPS at `*.<VM-IP>.sslip.io`, from a cluster CA the operator can export | TLS handshake against the exported CA |
| E2 | A single sign-on identity provider (OIDC) with users `alice` and `bob` and a group `team-a` that holds only `alice` | Login flow |
| E3 | The registry reachable at its own hostname (`artifacts.<domain>`), console and API on one hostname | `GET /health` 200 through the gateway |
| E4 | Users sign in to the registry through the identity provider | The registry advertises the IdP as its OIDC sign-in provider |
| E5 | `alice` (in `team-a`) signs in through the IdP and is a registry administrator | OIDC flow, then `/api/v1/auth/me` reports `is_admin: true` |
| E6 | `bob` (not in `team-a`) signs in through the IdP and is not an administrator | Same flow, `is_admin: false` |
| E7 | A PyPI index at `/pypi/pypi/simple/` resolves packages from pypi.org through the registry (pull-through cache, anonymous read) | The simple page for `six` lists files and one downloads |
| E8 | The whole state is reproducible from files the operator authored | Repeat runs |

Why this shape: the registry authenticates its own users and package
clients (pip, docker) use basic or bearer credentials, so access is gated at
the application, not at the gateway. "Group-restricted" therefore means
"group `team-a` administers the registry", which is what `OIDC_ADMIN_GROUP`
does, rather than "group `team-a` may reach it".

## Deliberately NOT required

The registry's full stack (vulnerability scanning with Trivy, SBOM analysis
with Dependency-Track, the OpenSearch accelerator) is switched off on both
arms: the 16 GiB benchmark VM cannot hold it next to the platform. Both arms
install the same set (backend, console, Postgres), so the comparison is
unaffected. The pack also seeds conda and HuggingFace indexes; the by-hand
arm creates only the PyPI index the end state needs.
