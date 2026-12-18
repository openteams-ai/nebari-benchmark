# nebari-bigbang arm

The `nebari-fixed2` runbook on a cluster that carries Big Bang 4.3.0's
admission baseline. Findings: [`results/findings-bigbang.md`](../../results/findings-bigbang.md).

Files:

- `steps.yaml`: the runbook; step `bigbang-baseline` (not counted) installs
  upstream Kyverno 3.10.0, Gateway API v1.7.0 CRDs, the policy bundle and
  cert-manager v1.21.3 before NIC runs.
- `bigbang-4.3.0-policies.yaml`: Big Bang's Kyverno policies exactly as the
  umbrella chart renders them, with one overlay: Nebari's registries on
  `restrict-image-registries`. Made with

      git clone --depth 1 --branch 4.3.0 https://repo1.dso.mil/big-bang/bigbang.git
      helm template bigbang bigbang/chart -n bigbang \
        --set registryCredentials.username=x --set registryCredentials.password=y \
        | (extract the "defaults" and "common" keys of Secret bigbang-kyverno-policies-values)
      git clone --depth 1 --branch 3.3.4-bb.95 https://repo1.dso.mil/big-bang/product/packages/kyverno-policies.git
      helm template kyverno-policies kyverno-policies/chart -n kyverno -f common.yaml -f defaults.yaml
      (keep ValidatingPolicy, MutatingPolicy, PolicyException; set allowedRegistries)

- `bigbang-4.3.0-policies-nebari-overlay.yaml`: the same bundle with
  `argocd`, `keycloak` and `monitoring` removed from the
  `update-automountserviceaccounttokens*` policies (finding 1). Applied on
  the VM after the first `nic deploy` failed; the arm's baseline step still
  installs the un-overlaid bundle so a fresh run reproduces finding 1.

The harness serves these from `~/nebari-benchmark-bin/bigbang/` on the host
(http://192.168.122.1:8099/bigbang/); copy them there before a run. Note
that upstream Kyverno ships with PolicyExceptions disabled
(`features.policyExceptions.enabled=false`); Big Bang's own install enables
them, so for exception-based overlays run
`helm upgrade kyverno ... --set features.policyExceptions.enabled=true --set features.policyExceptions.namespace=kyverno`.
