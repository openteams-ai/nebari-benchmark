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
# k3s applies its bundled manifests after the node is Ready: wait for them to exist first.
for d in coredns local-path-provisioner; do
  for i in \$(seq 1 120); do kubectl -n kube-system get deploy/\$d >/dev/null 2>&1 && break; sleep 2; done
  kubectl -n kube-system rollout status deploy/\$d --timeout=300s >/dev/null
done
kubectl get nodes -o wide
# Stand-in for the Git server a program already has (GitLab, GitHub, ...):
# an SSH-only 'git' account on the VM. Creating repos and keys on it is arm work.
sudo useradd -m -s /usr/bin/git-shell git 2>/dev/null || true
sudo install -d -o git -g git -m 0700 /home/git/.ssh
sudo install -d -o git -g git -m 0755 /srv/git
EOF
