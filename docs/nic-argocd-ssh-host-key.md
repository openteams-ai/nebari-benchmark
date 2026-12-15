# NIC: Argo CD cannot read a self-hosted SSH GitOps repository (5-minute stall)

Found 2026-12-14 with NIC v0.19.0, while running this benchmark.

## Summary

When the GitOps repository uses SSH and the Git server is not one Argo CD
already knows (github.com, gitlab.com and similar), NIC checks the server's
host key for its own Git client but never gives that key to Argo CD. Argo CD
refuses to read the repository, nothing deploys, and `nic deploy` waits
5 minutes for a gateway load balancer that cannot appear, then exits 0.

Reproduced in every affected benchmark run, on v0.19.0 and on main
(1a3dcf0). It costs 2 manual security steps, and the platform does not start
deploying until they are done.

**Fix proposed upstream:** [nebari-infrastructure-core#827](https://github.com/nebari-dev/nebari-infrastructure-core/pull/827)
(draft). Measured with it: total 16.6 min against 23.8 min without it, no
manual step (one run each, `runs/20261215T014240Z-nebari-main-fixed` and
`runs/20261215T014235Z-nebari-main`).

## Who is affected

| Setup | Affected | Why |
|---|---|---|
| SSH to a self-hosted GitLab, Gitea or plain Git server (typical on-prem or air-gapped) | Yes | Host key not in Argo CD's built-in list, and NIC does not add it |
| SSH to github.com, gitlab.com, Bitbucket or Azure DevOps | No | Argo CD ships these host keys |
| HTTPS with a token, any host | No | No SSH host key involved |

What matters is the Git host and protocol, not whether the cluster runs on
AWS or on-premises.

## Evidence

**Code (v0.19.0).** `pkg/argocd/secrets.go`, `ConfigureGitRepoAccess`, creates
Argo CD's repository secret with only `url` and `sshPrivateKey`. It never
writes `argocd-ssh-known-hosts-cm` and never sets `insecure` on the secret.
`insecure_skip_host_key_verification`
(`pkg/providers/repository/existing/config.go`) reaches only NIC's own Git
client (`pkg/git/auth.go`), so NIC can push while Argo CD cannot read.

**Argo CD**, on `nebari-root` right after `nic deploy` applies it:

```
Failed to load target state: failed to generate manifest for source 1 of 1:
rpc error: code = Unknown desc = failed to list refs:
ssh: handshake failed: knownhosts: key is unknown
```

**Timeline**, run `runs/20261214T225857Z-nebari` (UTC, from
`output/06-nic-deploy.log`):

| Time | Event |
|---|---|
| 23:00:06 | `nic deploy` starts; GitOps repository written and pushed |
| 23:00:45 | Argo CD installed, repository secret created, root app applied |
| 23:00:45 | Argo CD cannot read the repository; nothing deploys |
| 23:00:45 | NIC waits for the gateway load balancer (5-minute timeout, `pkg/endpoint/endpoint.go`) |
| 23:05:45 | "Could not retrieve load balancer endpoint"; `nic deploy` exits 0 |
| 23:05:46 | Runbook workaround adds the host key to Argo CD |
| after | Platform rolls out; the load balancer gets its address |

In the cluster snapshot (`cluster/pods.txt`), argocd-repo-server is 5 minutes
younger than the other Argo CD pods, because the workaround restarted it.

| Run | `nic deploy` (s) | Workaround (s) |
|---|---|---|
| 20261214T225857Z-nebari | 341 | 17 |
| 20261214T223149Z-nebari | 340 | 16 |
| 20261214T221410Z-nebari | 344 | 16 |
| 20261214T190407Z-nebari | 345 | 18 |

Run `20261214T172428Z-nebari` had no workaround yet and never deployed.

## Reproduce

1. Any Kubernetes cluster, and a Git server Argo CD does not know, over SSH.
2. The Git server's host key in `~/.ssh/known_hosts` where NIC runs.
3. `nic deploy` with `cluster: existing`, `repository: existing`, `auth: ssh`.
4. `kubectl -n argocd get application nebari-root` shows the `knownhosts`
   error; no other applications appear.

Or: `harness/run.sh nebari` here, without the `argocd-trust-git-host-key`
step in `arms/nebari/steps.yaml`.

## Proposed fixes

1. With SSH auth, add the repository host's key (from the known_hosts NIC
   already verified against) to `argocd-ssh-known-hosts-cm`. Removes both
   manual steps and the stall.
2. When `insecure_skip_host_key_verification` is set, also set
   `insecure: "true"` on Argo CD's repository secret.
3. After applying the root application, check it for a `ComparisonError` and
   fail with that message, instead of timing out on the load balancer.
4. Optional: do not block on the load balancer when no DNS provider is
   configured; the endpoint is then only used to print DNS guidance.

## Workaround

```bash
cur=$(kubectl -n argocd get cm argocd-ssh-known-hosts-cm -o jsonpath='{.data.ssh_known_hosts}')
new=$(printf '%s\n%s\n' "$cur" "$(ssh-keyscan -t ed25519,ecdsa,rsa <git-host> 2>/dev/null)")
kubectl -n argocd patch cm argocd-ssh-known-hosts-cm --type merge \
  -p "$(python3 -c 'import json,sys; print(json.dumps({"data":{"ssh_known_hosts":sys.argv[1]}}))' "$new")"
kubectl -n argocd rollout restart deploy/argocd-repo-server
kubectl -n argocd annotate application nebari-root argocd.argoproj.io/refresh=hard --overwrite
```

Or use HTTPS with a token.

## Related

- [#378](https://github.com/nebari-dev/nebari-infrastructure-core/issues/378)
  (closed) turned on host key verification for NIC's own Git client; Argo CD
  was not covered.
- [#531](https://github.com/nebari-dev/nebari-infrastructure-core/issues/531)
  (open) false key-mismatch in NIC's own client.

## Measured with the fix

Both binaries built from main `1a3dcf0`; runs side by side on one host.

| | main | main + fix |
|---|---|---|
| Argo CD reads the repository after `nic deploy` | no, manual fix needed | yes |
| `nic deploy` (s) | 351 | 350 |
| Manual host-key step (s) | 18 | not needed |
| Foundational apps healthy after `nic deploy` (s) | 527 | 218 |
| data-science-pack healthy after commit (s) | 503 | 400 |
| Total (min) | 23.8 | 16.6 |

The fix does not shorten `nic deploy` itself: NIC still waits up to 5 minutes
for the load balancer, because the platform takes longer than that to bring
the gateway up. The time saved comes from Argo CD syncing during that wait
instead of after it. Fixes 3 and 4 above would address the wait itself.

## Not yet verified

- More than one run with the fix.
- HTTPS to a Git server with a private CA probably fails the same way.
