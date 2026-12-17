# nebari-operator: two NebariApps cannot share a hostname (and the suggested fix routes over plain HTTP)

Found 2026-12-17 with nebari-operator v0.2.0 (the version NIC v0.19.0
installs), while adding the Artifact Keeper workload to this benchmark.

## Summary

A pack that needs two Services on one hostname, path-split (here: a console
at `/` and an API at `/api`, `/v2`, `/pypi`, ... on `artifacts.<domain>`,
because the OCI protocol needs `/v2` at the domain root), cannot express
that as two `NebariApp`s. The operator gives every NebariApp its own HTTPS
listener on the shared Gateway, named `tls-<app>-<namespace>` and bound to
the app's hostname, and the Gateway API rejects two listeners with the same
port, protocol and hostname. The second NebariApp stays `Ready=False` with
`GatewayListenerConflict`, its route is never created, and (under SSO) the
OIDC client Secret it would have produced never appears, so the workload's
backend cannot start.

The condition message says: *"Set routing.tls.enabled=false on all apps
sharing this hostname to use the shared wildcard HTTPS listener"*. Two
things are wrong with that:

1. With `routing.tls.enabled: false` the operator attaches the HTTPRoute to
   the Gateway's **`http` listener (port 80)**, not to the shared `https`
   one (`internal/controller/reconcilers/routing/httproute.go`, "TLS
   disabled → http"). The app would be served in clear text, and on a NIC
   cluster the `http` listener only carries the HTTP-to-HTTPS redirect.
2. On a NIC v0.19.0 cluster with `certificate.type: selfsigned` the shared
   `https` listener's certificate (`nebari-gateway-tls`) is not a wildcard:
   its names are the root, `keycloak.` and `argocd.` hostnames only. A route
   on that listener for any other hostname would serve a certificate
   without that name.

## What the pack does instead

One NebariApp (the console catch-all, which owns the listener, the
certificate, the landing-page entry and the SSO client) plus a plain
`HTTPRoute` for the API paths with `parentRefs[].sectionName:
tls-<release>-<namespace>`, the listener the operator creates. The listener
admits routes from the app's namespace, and Envoy picks the longest path
prefix across both routes. This works (verified live and by the `nebari-ak`
runs) but depends on the operator's listener naming, which is not part of
the CRD contract.

## What would fix it upstream

Either of:

- Share one listener per hostname: when a second NebariApp names a hostname
  that already has a listener, attach its route to that listener instead of
  creating another (the certificate is the same either way).
- Let a NebariApp carry more than one backend (`routing.routes[].service`),
  so a path-split app is one resource.

And in any case: have `routing.tls.enabled: false` mean "no per-app
listener, attach to the shared `https` listener", as the message promises,
or change the message.

## Also found: group claims are full paths

Under `provisionClient: true` with the `groups` scope, the operator attaches
a group-membership mapper with `full.path=true`, so the `groups` claim holds
`/team-a`, not `team-a`. The pack's documentation said the opposite. Any
application that compares a configured group name with the claim verbatim
(Artifact Keeper's `OIDC_ADMIN_GROUP` does) must be given the full path.
Fixed in the pack's documentation and runbooks; worth stating in the
operator's documentation.
