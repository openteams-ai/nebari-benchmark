#!/usr/bin/env bash
# Snapshot the final cluster state from the VM. Usage: collect.sh <outdir> <ssh-prefix...>
set -uo pipefail
out=${1:?outdir}; shift
mkdir -p "$out"
"$@" 'k3s --version' >"$out/k3s-version.txt" 2>&1
"$@" 'kubectl version -o json' >"$out/kubectl-version.json" 2>&1
"$@" 'kubectl get nodes -o wide' >"$out/nodes.txt" 2>&1
"$@" 'kubectl get pods -A -o wide' >"$out/pods.txt" 2>&1
"$@" 'kubectl get svc,ingress,gateway,httproute -A 2>/dev/null' >"$out/routes.txt" 2>&1
"$@" 'command -v helm >/dev/null && helm list -A -o json || echo "[]"' >"$out/helm-releases.json" 2>&1
"$@" 'command -v nic >/dev/null && nic version || true' >"$out/nic-version.txt" 2>&1
# Every image actually running, with its resolved digest.
"$@" "kubectl get pods -A -o jsonpath='{range .items[*]}{range .status.containerStatuses[*]}{.image}{\"\\t\"}{.imageID}{\"\\n\"}{end}{end}' | sort -u" \
  >"$out/images.tsv" 2>&1
"$@" 'kubectl get applications.argoproj.io -A 2>/dev/null; kubectl get nebariapps -A 2>/dev/null' >"$out/gitops.txt" 2>&1
"$@" 'kubectl get networkpolicies -A' >"$out/networkpolicies.txt" 2>&1
exit 0
