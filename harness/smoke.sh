#!/usr/bin/env bash
# Check the host can run the benchmark: create a VM, install the baseline, destroy it.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
vm=bench-smoke-$$ d=$(mktemp -d)
trap '"$root/infra/vm.sh" destroy "$vm"; rm -rf "$d"' EXIT
"$root/infra/vm.sh" image >/dev/null
t0=$(date +%s)
ip=$("$root/infra/vm.sh" create "$vm" "$d/key" 2>/dev/null | tail -1)
echo "vm $vm up at $ip in $(( $(date +%s) - t0 ))s"
t1=$(date +%s)
"$root/harness/baseline.sh" ssh -i "$d/key/id_ed25519" -o BatchMode=yes -o StrictHostKeyChecking=no \
  -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR "bench@$ip"
echo "baseline ready in $(( $(date +%s) - t1 ))s"
