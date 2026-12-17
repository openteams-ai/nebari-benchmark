#!/usr/bin/env bash
# One benchmark run: fresh VM -> baseline -> arm runbook -> acceptance -> collect -> destroy.
#
#   harness/run.sh <arm> [--keep] [--note "text"]
#
# Every run is kept under runs/<run-id>/, pass or fail. Run on the libvirt host.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
arm=${1:?usage: run.sh <arm> [--keep] [--note text]}; shift
keep=0 note=""
while (($#)); do
  case "$1" in
    --keep) keep=1 ;;
    --note) note=$2; shift ;;
    *) echo "unknown arg $1" >&2; exit 2 ;;
  esac
  shift
done
steps="$root/arms/$arm/steps.yaml"
[[ -f "$steps" ]] || { echo "no runbook $steps" >&2; exit 2; }
# shellcheck source=../infra/versions.env
source "$root/infra/versions.env"

run_id="$(date -u +%Y%m%dT%H%M%SZ)-$arm"
out="$root/runs/$run_id"
vm="bench-$arm-$(date -u +%H%M%S)"
mkdir -p "$out"
exec > >(tee -a "$out/run.log") 2>&1

result=fail
cleanup() {
  [[ -n "${load_pid:-}" ]] && kill "$load_pid" 2>/dev/null || true
  if [[ -n "${ip:-}" ]]; then "$root/harness/collect.sh" "$out/cluster" "${sshc[@]}" || true; fi
  python3 - "$out" "$result" <<'PY' || true
import json, sys, pathlib
out, result = pathlib.Path(sys.argv[1]), sys.argv[2]
meta = json.loads((out / "meta.json").read_text())
meta["result"] = result
(out / "meta.json").write_text(json.dumps(meta, indent=2))
PY
  if ((keep)); then echo "kept VM $vm (${ip:-no ip}); destroy with: infra/vm.sh destroy $vm"
  else "$root/infra/vm.sh" destroy "$vm"; fi
  echo "run $run_id: $result -> runs/$run_id"
}
trap cleanup EXIT

"$root/infra/vm.sh" image >/dev/null
"$root/harness/hostload.sh" "$out/hostload.csv" & load_pid=$!

ip=$("$root/infra/vm.sh" create "$vm" "$out/key" | tail -1)
sshc=(ssh -i "$out/key/id_ed25519" -o BatchMode=yes -o StrictHostKeyChecking=no
      -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ServerAliveInterval=30 "bench@$ip")
domain="${ip//./-}.sslip.io"

python3 - "$out/meta.json" <<PY
import json, os, platform, subprocess, sys
lock = dict(l.split("=", 1) for l in open("$root/infra/image.lock").read().split())
versions = dict(l.split("=", 1) for l in open("$root/infra/versions.env").read().splitlines() if l and not l.startswith("#"))
git = lambda *a: subprocess.run(["git", "-C", "$root", *a], capture_output=True, text=True).stdout.strip()
json.dump({
  "run_id": "$run_id", "arm": "$arm", "vm": "$vm", "vm_ip": "$ip", "domain": "$domain",
  "note": """$note""", "host": os.environ.get("BENCH_HOST_LABEL", "bench-host"), "host_cpu": open("/proc/cpuinfo").read().split("model name")[1].split(":")[1].split("\n")[0].strip(),
  "host_cpus": os.cpu_count(), "image": lock, "versions": versions,
  "repo_commit": git("rev-parse", "HEAD"), "repo_dirty": bool(git("status", "--porcelain")),
}, open(sys.argv[1], "w"), indent=2)
PY

echo "== baseline (not counted) on $vm $ip"
t0=$(date +%s)
"$root/harness/baseline.sh" "${sshc[@]}" >"$out/baseline.log" 2>&1
echo "{\"baseline_seconds\": $(( $(date +%s) - t0 ))}" >"$out/baseline.json"

echo "== arm: $arm"
vars=(--var "DOMAIN=$domain" --var "VM_IP=$ip")
while IFS='=' read -r k v; do [[ -n "$k" && "$k" != \#* ]] && vars+=(--var "$k=$v"); done <"$root/infra/versions.env"
python3 "$root/harness/steprun.py" --steps "$steps" --out "$out" --ssh "${sshc[*]}" "${vars[@]}"

echo "== acceptance"
# The runbook may name its acceptance script (acceptance: check_ak.py); default check.py.
check=$(python3 -c 'import sys, yaml; print(yaml.safe_load(open(sys.argv[1])).get("acceptance", "check.py"))' "$steps")
"${sshc[@]}" 'cat > ~/check.py' <"$root/acceptance/$check"
if "${sshc[@]}" 'python3 ~/check.py' >"$out/acceptance.json"; then result=pass; fi
cat "$out/acceptance.json"
