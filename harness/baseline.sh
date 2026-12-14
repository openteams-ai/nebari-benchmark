#!/usr/bin/env bash
# Install the shared baseline in the VM: k3s (pinned), Traefik off, kubectl for
# user bench. Not counted toward either arm. Usage: baseline.sh <ssh-prefix...>
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
# shellcheck source=../infra/versions.env
source "$here/infra/versions.env"

"$@" bash -s <<EOF
set -euo pipefail
curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION='${K3S_VERSION}' \
  INSTALL_K3S_EXEC='server --disable traefik --write-kubeconfig-mode 0644' sh -s - >/dev/null
mkdir -p ~/.kube && cp /etc/rancher/k3s/k3s.yaml ~/.kube/config && chmod 600 ~/.kube/config
for i in \$(seq 1 120); do
  kubectl get nodes 2>/dev/null | grep -q ' Ready' && break; sleep 2
done
kubectl -n kube-system rollout status deploy/coredns --timeout=300s >/dev/null
kubectl -n kube-system rollout status deploy/local-path-provisioner --timeout=300s >/dev/null
kubectl get nodes -o wide
EOF
