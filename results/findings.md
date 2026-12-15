# Findings so far (2026-12-14, N>=3 passing runs per arm, three arms)

Host: a shared lab server (2x Xeon E5-2680 v2, 40 threads, 108 GiB), shared with CI runners.
VM: 8 vCPU / 16 GiB, Ubuntu 24.04 (serial 20261213), k3s v1.35.11+k3s1 baseline.
Passing runs: nebari 20261214T190407Z, T221410Z, T223149Z; by hand T191153Z, T221415Z, T223154Z. Runs 2-3 ran both arms concurrently on the host.

Three arms reach the same end state (spec/end-state.md, checks E1-E6):

- **nebari**: NIC + data-science-pack.
- **diy (minimum by hand)**: only what the end state needs, installed directly. The floor.
- **diy-full (like-for-like by hand)**: the platform NIC installs (Argo CD GitOps,
  cert-manager, trust-manager, Envoy Gateway, CloudNativePG, Keycloak, OTel
  collector) built by hand from the same charts at NIC's pinned versions, with
  JupyterHub delivered through Argo CD. Leaner than NIC: no landing page, no
  resource tuning, no operator (its per-app work done by hand once).

| Metric | Nebari | Minimum by hand | Like-for-like by hand |
|---|---|---|---|
| Operator steps | 11 | 21 (15-17 if lean) | 21 |
| Security steps | 9 | 16 | 18 |
| Config lines written | 63 | 245 | 381 |
| Files written | 2 | 5 | 7 |
| Components integrated | 2 (4-5 incl. those touched directly) | 6 | 9 |
| Unattended execution, median (range) | 18.7 min (16.3-22.6), N=4 | 4.2 min (4.2-5.0), N=3 | 8.6 min (8.2-12.4), N=3 |

For scale: NIC itself wrote about 1,400 lines (non-blank, non-comment) of
platform configuration into the Git repository (38 files), plus Argo CD install
values held in its code. The like-for-like arm's 381 lines achieve the same
working end state with far less, which keeps that arm conservative.

Execution time: Nebari's platform takes about 11-12 minutes to settle against
about 7 for the like-for-like arm. Likely causes (not yet profiled): sync-wave
ordering, CPU limits on platform pods, and components the by-hand arm omits
(operator, landing page, realm-setup job). Execution time is unattended
machine time; it is not operator effort.

## Read these numbers with the following caveats

1. **N=3 per arm, all passing.** Step, security and line counts are properties of the runbook and identical across runs; repetition shows the runbooks reproduce, and gives the wall-clock spread.
2. **Wall-clock favors by hand.** Nebari installs more than the end state
   requires (ArgoCD, CloudNativePG, trust-manager, OpenTelemetry collector,
   landing page) and reconciles through GitOps polling; 16 of its 22.6 minutes
   are waiting. None of that extra is counted in Nebari's favor anywhere.
   Execution time is machine time, not operator time.
3. **Hindsight favors by hand.** The by-hand runbook was written after the
   Nebari runbook, so it already included the hub-to-Keycloak in-cluster
   backchannel workaround discovered on the Nebari side. A first-time
   engineer would hit that too.
4. **Development effort (not yet a headline metric).** Recorded failed runs:
   Nebari 2, by hand 0. Additional debug iterations on kept/dev VMs (outside
   `runs/`): Nebari 5, by hand 1. The by-hand side needed fewer iterations,
   partly because of (3), and partly because NIC is early-stage software
   ("under heavy development" per its README). Like-for-like arm: 1 recorded
   failed run, plus 2 fixes on a kept VM (chart key for known hosts; deploy
   key not used for clone), and Argo CD SSO dropped for parity.
5. **Hands-on human time is not measured yet.** Needs a timed human run.
6. **By-hand runbook not yet reviewed** by someone outside the Nebari team.

## Friction found on the Nebari arm (all included in its counts)

| # | Issue | Workaround in runbook | Counted as |
|---|---|---|---|
| 1 | NIC's `existing` cluster provider rejects a local GitOps repo | create a repo on a Git server + deploy key | 2 steps (1 security) |
| 2 | NIC's `insecure_skip_host_key_verification` is not passed to ArgoCD; ArgoCD rejects the self-hosted Git server's host key, nothing deploys | record host key for NIC, add it to `argocd-ssh-known-hosts-cm`, restart repo-server | 2 security steps |
| 3 | data-science-pack namespace must carry `nebari.dev/managed=true`, otherwise the operator skips the NebariApp and the hub crash-loops (missing `/etc/oauth/issuer-url`) | `managedNamespaceMetadata` in the Application | 3 config lines |
| 4 | Hub's OAuth token exchange fails TLS against the self-signed cluster CA even though the pack's merged CA bundle works for curl/python in the same container | `keycloak.backchannelURL` in-cluster | 1 config line |
| 5 | data-science-pack lets every realm user in (`allow_all = True`); restricting to a group needs a hub config override | `hub.extraConfig` snippet | 3 config lines |

| 6 | Argo CD single sign-on is configured but broken with a self-signed CA (argocd-server cannot verify Keycloak: x509 unknown authority); admin password login only | none; the like-for-like arm omits Argo CD SSO for parity | not counted |
| 7 | `nic deploy` waits up to 5 minutes for the gateway's load balancer and gives up before it is ready (it continues, but the wait is spent inside the deploy command) | none | part of execution time |

Issues 1, 2 and 4 would not appear on a cloud deployment with a public Git
host and public certificates; they are specific to self-hosted/self-signed
environments, which is the DoW on-prem case.

## Included with Nebari, not counted

GitOps (ArgoCD) with the whole platform in a Git repo, an OpenTelemetry
collector, a landing page, operator-provisioned per-app OIDC clients and TLS
certificates, a managed Postgres (CloudNativePG) for Keycloak, and a
cluster-wide CA trust bundle.

## Independent audit (2026-12-14)

A reviewer with no part in writing the runbooks recounted everything from the
YAML and the run evidence. Counts matched exactly; authored files match the
runbooks byte for byte; steps.jsonl matches the YAML. Changes made as a result:

- **Security tagging made consistent** (rule now written in METHOD.md). The
  first tagging left Nebari's `nic-deploy`, `write-nebari-config`,
  `write-pack-application`, `commit-pack` and `create-gitops-repo` untagged
  while DIY's equivalents were tagged. Security steps went from 4 vs 14
  (71% fewer) to 9 vs 16 (44% fewer).
- **Steps should be quoted as a range.** A leaner by-hand runbook (merge the
  hub route into the gateway file, apply files together, drop the two
  `decision` steps) is about 15-17 steps. Present Nebari 11 vs by hand 15-21.
- **Disclosed:** the uncounted baseline creates a Git server that only the
  Nebari arm uses. Most programs already have one (GitLab), but it is a
  prerequisite the by-hand arm does not need.
- **Not to be presented:** failed attempts (2 vs 0); hindsight bias makes it
  meaningless.
