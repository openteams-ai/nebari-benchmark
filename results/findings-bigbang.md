# Can Nebari run on Big Bang? (2026-12-18)

Brandon asked whether Nebari (NIC v0.19.0 + the two pending fixes used for the
demo clips) runs on [Big Bang](https://repo1.dso.mil/big-bang/bigbang), the
DoD Platform One baseline. Short answer: **not out of the box, and the
blockers are all known and fixable.** Big Bang's admission policies reject or
rewrite parts of what NIC installs, and two of NIC's components collide with
components Big Bang already runs. Everything below was observed on a real
cluster, not inferred from docs.

## What was tested, and what was not

Big Bang's own images come only from registry1.dso.mil (Iron Bank), which
needs an account, and there is none on this host. So the test cluster carries
Big Bang's *control surface* at the versions Big Bang 4.3.0 pins, from the
upstream projects instead of Iron Bank:

| Big Bang 4.3.0 piece | On the test cluster | Faithful? |
|---|---|---|
| Kyverno 3.10.0 (v1.20.0), `kyverno-policies` 3.3.4-bb.95 | upstream Kyverno 3.10.0 + the policy set rendered from the Big Bang umbrella chart (`helm template`), 31 ValidatingPolicies, 6 MutatingPolicies, 15 PolicyExceptions | yes, byte-for-byte the same policies |
| cert-manager v1.21.3 (enabled by default, namespace `cert-manager`) | upstream chart v1.21.3 with CRDs, installed before NIC | yes |
| Gateway API CRDs v1.7.0 (installed because Istio ambient is the default) | upstream `standard-install.yaml` v1.7.0 | yes |
| Istio ambient (istiod, ztunnel, CNI, ingress gateways) | not installed | **no**; Iron Bank only |
| Loki, Alloy, Tempo, Grafana, kube-prometheus, NeuVector, Kiali | not installed | no; Iron Bank only, and they do not interact with Nebari |
| Flux (Big Bang's GitOps engine) | not installed | no; Big Bang packages were installed once by Helm, so nothing reverts what NIC overwrites (see cert-manager below; real Big Bang would fight back every reconcile) |

One overlay was applied before NIC ran, the one any non-Iron-Bank workload
needs on Big Bang: Nebari's registries added to `restrict-image-registries`
(it ships allowing only `registry1.dso.mil` and `registry.dso.mil`). The
list, copied from the images a healthy take-3 cluster runs: `quay.io/`,
`ghcr.io/`, `docker.io/`, `registry-1.docker.io/`, `ecr-public.aws.com/`,
`registry.k8s.io/`, plus three unqualified names NIC and the pack use with no
registry at all: `busybox`, `otel/`, `bitnami/`.

Arm: `arms/nebari-bigbang` (the `nebari-fixed2` runbook with a Big Bang
stand-in step in front). Run: `runs/20261218T000630Z-nebari-bigbang`
(first attempt) plus `resume2/` and `resume3/` in the same directory (the
runbook resumed from `nic-deploy` and from `create-group-and-users` after
each operator-side fix). Policy bundles: `~/nebari-benchmark-bin/bigbang/`.

## Findings, in the order they bit

### 1. Namespace collision with Big Bang's zero-trust service-account policy (blocks `nic deploy`)

Big Bang's `update-automountserviceaccounttokens-*` MutatingPolicies set
`automountServiceAccountToken: false` on **every ServiceAccount** in a list
of namespaces that Big Bang reserves for its own packages, then hand tokens
back only to the pods of those packages by name. The list includes `argocd`,
`keycloak` and `monitoring`, which are exactly the namespaces NIC hardcodes
for its Argo CD, Keycloak and OpenTelemetry collector.

Result on a stock Big Bang: NIC's `helm install argo-cd` pre-install hook
(`argocd-redis-secret-init`, which runs `argocd admin redis-initial-password`
against the API) gets no token, exits 20 with "no configuration has been
provided", the hook times out after 5 min, and Argo CD is never installed.
Two side effects worth fixing in NIC regardless:

- `nic deploy` logs the failure as WARN and **exits 0**. The harness marked
  the step "ok". The old `wait-foundational` step then passed vacuously
  because zero Applications is "all healthy"; the arm now requires at least
  one Application (other arms still have the old check; it only matters when
  Argo CD is missing).
- The hook pod's container creation stalled 5.5 min between image pull and
  start, which is what ate the Helm timeout.

Operator-side fix used for the rest of the test: drop `argocd`, `keycloak`
and `monitoring` from the three automount policies and their exception (a
`kyvernoPolicies.values` overlay in Big Bang terms). Better fix in NIC: make
the namespaces configurable, or document the overlay. With the overlay,
`nic deploy` returned in 333 s and 10 of 14 foundational Applications went
Synced/Healthy on the first sync.

### 2. `nebari-landingpage`: `bitnami/kubectl:latest` (Deny, `disallow-image-tags`)

The landing page chart's `redis-init` hook Job uses a `:latest` tag. Denied at
admission, the hook never completes, the Application sits at
`OutOfSync / Missing` forever. Fix in the chart: pin the tag (and fully
qualify the registry, see the overlay above). The chart's Redis itself is
`registry-1.docker.io/bitnami/redis:latest`, same problem one step later.

### 3. `opentelemetry-collector`: hostPort on the agent DaemonSet (Deny, `restrict-host-ports`)

`DaemonSet/opentelemetry-collector-agent` sets `hostPort`; Big Bang forbids
any. The sync fails (`SyncFailed`), the Application stays `OutOfSync`, no
collector pods run. The same pods also run as root with no capability drop,
which `require-non-root-user` / `require-drop-all-capabilities` would deny
next. Fix in NIC: drop the hostPorts (use a Service) and set a non-root
securityContext, or make the collector optional.

### 4. `keycloak-realm-setup` Job: no securityContext (mutated to uid 65534, then denied)

NIC's realm-setup Job sets no securityContext. Big Bang's
`add-default-securitycontext` MutatingPolicy fills in
`runAsUser/runAsGroup/fsGroup: 65534`, so `kcadm.sh config credentials`
cannot write its config file, every later `kcadm` call fails with "No server
specified", and the `nebari` realm is never created (Argo CD SSO, the hub and
every pack login depend on it). The Job's own loop hides this: it retries 60
times with stderr discarded and then carries on. With the mutation excepted
for the namespace, the same Job is denied outright by `require-non-root-user`
and `require-non-root-group`. Fix in NIC: set `runAsNonRoot: true`,
`runAsUser/runAsGroup: 1000` (the Keycloak image user), `drop: [ALL]`,
`allowPrivilegeEscalation: false`, seccomp `RuntimeDefault`; and make the
loop fail when it gives up. Verified: the same manifest with that
securityContext ran to completion in 59 s under the full policy set.

### 5. Two cert-managers in one namespace (silent downgrade)

Big Bang installs cert-manager v1.21.3 into `cert-manager` by default
(`packages.certManager.enabled: true`). NIC's Argo CD Application installs
cert-manager v1.17.2 into the same namespace with the same release name, and
NIC has no option to skip it. On the test cluster Argo CD simply overwrote
the Deployments and CRDs: `helm list` still says v1.21.3, the pods run
v1.17.2. On real Big Bang, Flux reconciles the HelmRelease every 10 min and
would flip it back; the two controllers would fight indefinitely. Fix: a NIC
option to use an existing cert-manager (and trust-manager), or the operator
sets `packages.certManager.enabled: false` (only `monitoring` depends on it
in 4.3.0).

### 6. Gateway API CRDs: no conflict observed

Big Bang's v1.7.0 CRDs stayed in place; Envoy Gateway v1.9.x ran against
them and the Gateway and HTTPRoutes programmed normally.

### 7. Audit-mode findings (reported, not blocking)

From `kubectl get policyreports -A` after the foundational layer settled:

| Policy (Audit) | What it flags in Nebari |
|---|---|
| `require-labels` | no `app.kubernetes.io/version` label on envoy-gateway (7 objects), keycloak (3), cloudnative-pg (3), nebari-operator (3) |
| `disallow-auto-mount-service-account-token` | Argo CD (17 objects), trust-manager, envoy-gateway set `automountServiceAccountToken: true` explicitly |
| `disallow-auto-mount-service-account-token-serviceaccounts` | every Nebari ServiceAccount leaves automount on (argocd 7, cert-manager 5, keycloak 3, cnpg-system 2, nebari-operator-system 2, monitoring 2, nebari-system 2) |
| `require-istio-on-namespaces` | not triggered here (no Istio), but on real Big Bang every Nebari namespace would be reported for not being in the mesh |

### 8. Things real Big Bang adds that this test could not exercise

- **Istio ambient / ingress.** Big Bang's ingress gateways take the cluster's
  LoadBalancer on 80/443. NIC's Envoy Gateway wants its own LoadBalancer
  (the `gatewayClassName: envoy-gateway` is hardcoded). On the Big Bang
  quickstart (k3d + MetalLB pool) both get an IP; on a cluster with one
  external IP they collide. Nebari's namespaces would not be in the mesh
  (Big Bang labels only its own package namespaces), so no mTLS for Nebari
  and an Audit finding per namespace.
- **Flux.** Nothing reverts what Argo CD overwrites in this test; on real
  Big Bang it would (finding 5).
- **Iron Bank.** Every Nebari image comes from quay.io/ghcr.io/docker.io.
  Allow-listing them is a one-line overlay; a customer whose ATO requires
  Iron Bank images needs the images onboarded (Dockerfiles + hardening
  manifests through the Iron Bank pipeline), which is a separate project.

## Pack half (data-science pack, JupyterHub)

With findings 1 and 4 worked around (namespace overlay; the realm Job run once
by hand with the securityContext NIC should set), the rest of the runbook ran
unchanged from `create-group-and-users` (`resume3/`):

| Step | Result |
|---|---|
| create group + users in Keycloak | ok, 22 s |
| commit the pack Application | ok |
| wait for `data-science-pack` Healthy/Succeeded | ok, **420 s** (take-3 cluster without policies: 252 s to 415 s, so no measurable policy cost) |
| acceptance `check.py` E1 to E6 (TLS, hub reachable, anonymous sent to Keycloak, alice allowed, bob denied) | **pass**, `resume3/acceptance.json` |

The hub, proxy and image-puller pods were admitted as shipped; Big Bang's
mutating policies filled in `seccompProfile: RuntimeDefault`,
`capabilities.drop: [ALL]` and pod-level `runAsUser/runAsGroup: 65534`
(container-level `runAsUser: 1000` from the chart wins for the hub).

### 9. User notebook spawn: privileged `block-cloud-metadata` init container (Deny, `disallow-privileged-containers`)

"Start My Server" for alice failed silently from the user's point of view (no
pod ever appeared; the hub log shows the API server rejecting the pod with
`Policy disallow-privileged-containers failed`). The cause is the
Zero-to-JupyterHub default `singleuser.cloudMetadata.blockWithIptables: true`,
which adds a privileged, root, `NET_ADMIN` init container to every user pod
to firewall the cloud metadata IP. There is no cloud metadata service
on-prem. Fix: set `jupyterhub.singleuser.cloudMetadata.blockWithIptables: false`
in the pack's values (one line; verified: pushed to the GitOps repo, Argo CD
re-synced in under a minute, alice's pod was admitted with the mutated
securityContext, JupyterLab answered `200` on `/user/alice/api/status`
34 s after the spawn request). The pack's optional NFS server and
`nfs-client-installer` DaemonSet are also `privileged: true` and would be
denied if `sharedStorage.enabled` were on.

## Verdict

**Nebari runs on a Big Bang-policed cluster once six things change, none of
them architectural.** End state reached on the test cluster: platform up,
Keycloak SSO, the data-science pack synced, group-gated login enforced, a
notebook server running for a user, all with Big Bang 4.3.0's full Kyverno
policy set in Enforce mode.

What has to change, by owner:

| # | Owner | Change | Finding |
|---|---|---|---|
| 1 | Big Bang operator (values overlay) | allow Nebari's registries (or mirror the images) | overlay |
| 2 | Big Bang operator (values overlay) or NIC | keep `argocd`, `keycloak`, `monitoring` out of the automount policies, or let NIC use other namespace names | 1 |
| 3 | NIC | `keycloak-realm-setup` Job: explicit non-root securityContext; fail loudly when `kcadm` cannot log in; `nic deploy` must exit non-zero when Argo CD fails to install | 4, 1 |
| 4 | NIC | OpenTelemetry collector: no hostPort, non-root | 3 |
| 5 | NIC (landing page chart) | pin `bitnami/kubectl` and `bitnami/redis` tags, fully qualify registries | 2 |
| 6 | NIC | option to use the cluster's existing cert-manager (and trust-manager) instead of installing its own | 5 |
| 7 | data-science pack | `singleuser.cloudMetadata.blockWithIptables: false` default for on-prem; NFS pieces stay privileged (document) | 9 |
| 8 | NIC (later) | `app.kubernetes.io/version` labels, `automountServiceAccountToken` hygiene, Istio ambient enrolment, a configurable GatewayClass so Big Bang's Istio ingress can front Nebari | 7, 8 |

Not tested, and worth a day with a registry1 account: the same arm on the
real Big Bang quickstart (k3d + MetalLB + Istio ambient + Flux). The policy
findings above will hold there; what that run adds is the cert-manager fight
with Flux (finding 5) and the ingress question (finding 8).
