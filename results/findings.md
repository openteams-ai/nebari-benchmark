# Findings so far (2026-12-14, N=3 passing runs per arm)

Host: grace (2x Xeon E5-2680 v2, 40 threads, 108 GiB), shared with CI runners.
VM: 8 vCPU / 16 GiB, Ubuntu 24.04 (serial 20261213), k3s v1.35.11+k3s1 baseline.
Passing runs: nebari 20261214T190407Z, T221410Z, T223149Z; by hand T191153Z, T221415Z, T223154Z. Runs 2-3 ran both arms concurrently on the host.

| Metric | Nebari | By hand | Difference |
|---|---|---|---|
| Operator steps | 11 | 21 | 48% fewer |
| Security steps | 9 | 16 | 44% fewer |
| Config lines written | 63 | 245 | 74% fewer |
| Files written | 2 | 5 | |
| Components the operator integrates | 2 (4-5 counting ArgoCD, Keycloak, Git server touched directly) | 6 (5 without Helm) | |
| Execution wall-clock, median (min-max) | 17.5 min (16.3-22.6) | 4.2 min (4.2-5.0) | Nebari slower |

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
   ("under heavy development" per its README).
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
