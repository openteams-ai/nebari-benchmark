#!/usr/bin/env bash
# Stand a demo VM up to the point where the camera starts: fresh VM (hostname
# "demo"), the k3s baseline, then the arm's runbook up to and including
# --until (default write-nebari-config, where clip A starts). Nothing the
# camera shows has run yet.
#
#   demo/prepare.sh [--arm nebari|nebari-fixed|nebari-ak|diy-full-ak] [--name demo] [--until STEP]
#
# State (VM name, IP, domain, key) lands in demo/state/<name>/env; the runbook
# steps' evidence in demo/state/<name>/run/ in the benchmark's own format.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
arm=nebari name=demo until=write-nebari-config
while (($#)); do
  case "$1" in
    --arm) arm=$2; shift ;;
    --name) name=$2; shift ;;
    --until) until=$2; shift ;;
    *) echo "unknown arg $1" >&2; exit 2 ;;
  esac
  shift
done
steps="$root/arms/$arm/steps.yaml"
[[ -f "$steps" ]] || { echo "no runbook $steps" >&2; exit 2; }
# shellcheck source=../infra/versions.env
source "$root/infra/versions.env"
st="$root/demo/state/$name"
mkdir -p "$st"
exec > >(tee -a "$st/prepare.log") 2>&1
vm="demo-$name-$(date -u +%H%M%S)"

if [[ "$arm" != nebari ]] && ! ss -ltn | grep -q ':8099 '; then
  # the experimental arms fetch a locally built NIC, and nebari-ak the unreleased pack, from the host
  (cd "$HOME/nebari-benchmark-bin" && nohup python3 -m http.server 8099 >/dev/null 2>&1 &)
fi

"$root/infra/vm.sh" image >/dev/null
echo "== creating $vm"
ip=$("$root/infra/vm.sh" create "$vm" "$st/key" | tail -1)
sshc=(ssh -i "$st/key/id_ed25519" -o BatchMode=yes -o StrictHostKeyChecking=no
      -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ServerAliveInterval=30 "bench@$ip")
domain="${ip//./-}.sslip.io"
cat >"$st/env" <<ENV
VM=$vm
IP=$ip
DOMAIN=$domain
ARM=$arm
KEY=$st/key/id_ed25519
UNTIL=$until
NIC_VERSION=$NIC_VERSION
DATA_SCIENCE_PACK_VERSION=$DATA_SCIENCE_PACK_VERSION
AK_PACK_VERSION=$AK_PACK_VERSION
AK_PACK_REPO=$AK_PACK_REPO
AK_CHART_VERSION=$AK_CHART_VERSION
AK_CHART_REPO=$AK_CHART_REPO
ENV

echo "== demo cosmetics (hostname, vim, prompt); before k3s so the node name follows"
"${sshc[@]}" 'sudo hostnamectl set-hostname demo; echo "127.0.1.1 demo" | sudo tee -a /etc/hosts >/dev/null
  sudo apt-get update -q >/dev/null 2>&1; sudo apt-get install -y -q vim >/dev/null 2>&1'
"${sshc[@]}" 'cat >> ~/.bashrc; touch ~/.hushlogin' <"$root/demo/files/bashrc.sh"   # no login banner on camera
"${sshc[@]}" 'cat > ~/.vimrc' <"$root/demo/files/vimrc"

echo "== baseline (not counted) on $vm $ip"
"$root/harness/baseline.sh" "${sshc[@]}" >"$st/baseline.log" 2>&1

echo "== runbook $arm up to $until"
vars=(--var "DOMAIN=$domain" --var "VM_IP=$ip")
while IFS='=' read -r k v; do [[ -n "$k" && "$k" != \#* ]] && vars+=(--var "$k=$v"); done <"$root/infra/versions.env"
python3 "$root/harness/steprun.py" --steps "$steps" --out "$st/run" --ssh "${sshc[*]}" "${vars[@]}" \
  --until-step "$until"

# The stock arm needs the Argo CD host-key workaround after nic deploy (benchmark
# problem #1). Put that step's exact commands in a script so the camera shows one
# command, not seven lines of kubectl. The fixed arm has no such step.
python3 - "$steps" "$st/argocd-host-key.sh" "${vars[@]}" <<'PY' | "${sshc[@]}" 'cat > ~/fix-argocd-host-key.sh; chmod +x ~/fix-argocd-host-key.sh'
import string, sys, yaml
steps, out, *vars_ = sys.argv[1:]
vars_ = dict(v.split("=", 1) for v in vars_ if v != "--var")
book = yaml.safe_load(open(steps))
step = next((s for s in book["steps"] if s["id"] == "argocd-trust-git-host-key"), None)
body = string.Template(step["run"]).safe_substitute(vars_) if step else "true  # this arm needs no host-key fix\n"
print("#!/usr/bin/env bash\n# " + (step["desc"] if step else "no-op") + "\nset -euo pipefail\n" + body)
PY

# Pre-pull the JupyterLab image so a Start click in clip B does not stall on a
# multi-gigabyte pull (not counted, not on camera). Runs in the background.
if grep -q data-science-pack "$steps"; then
  "${sshc[@]}" 'nohup sudo k3s ctr images pull quay.io/nebari/nebari-data-science-pack-jupyterlab:sha-22afdc1 >/tmp/prepull.log 2>&1 &'
fi

echo "== ready: $vm $ip https://$domain  (state: $st)"
