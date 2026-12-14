#!/usr/bin/env bash
# Disposable benchmark VMs on a libvirt host.
#
#   infra/vm.sh image                  fetch + lock the base image (once)
#   infra/vm.sh create <name> <keydir> create a VM from the locked image, wait for ssh
#   infra/vm.sh ip <name>              print the VM's IPv4 address
#   infra/vm.sh destroy <name>         destroy the VM and delete its disks
#
# Env: BENCH_POOL (default /var/tmp/nebari-bench), LIBVIRT_DEFAULT_URI
# (default qemu:///system), BENCH_NET (default libvirt network "default").
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=versions.env
source "$here/versions.env"
pool=${BENCH_POOL:-/var/tmp/nebari-bench}
net=${BENCH_NET:-default}
export LIBVIRT_DEFAULT_URI=${LIBVIRT_DEFAULT_URI:-qemu:///system}
lock="$here/image.lock"
base="$pool/base-ubuntu-${UBUNTU_RELEASE}.img"
min_free_gb=40

die() { echo "vm.sh: $*" >&2; exit 1; }

cmd_image() {
  mkdir -p "$pool"
  local root="https://cloud-images.ubuntu.com/releases/${UBUNTU_RELEASE}"
  local file="ubuntu-${UBUNTU_RELEASE}-server-cloudimg-${UBUNTU_ARCH}.img"
  local serial sha url
  if [[ -f "$lock" ]]; then
    # shellcheck source=/dev/null
    source "$lock"
    url=$IMAGE_URL sha=$IMAGE_SHA256
  else
    serial=$(curl -fsSL "$root/release/unpacked/build-info.txt" | sed -n 's/^serial=//p')
    [[ -n "$serial" ]] || die "could not resolve image serial"
    url="$root/release-${serial}/${file}"
    sha=$(curl -fsSL "$root/release-${serial}/SHA256SUMS" | awk -v f="*$file" '$2==f{print $1}')
    [[ -n "$sha" ]] || die "no checksum for $file in release-${serial}"
    printf 'IMAGE_SERIAL=%s\nIMAGE_URL=%s\nIMAGE_SHA256=%s\n' "$serial" "$url" "$sha" >"$lock"
    echo "locked $url"
  fi
  if [[ ! -f "$base" ]] || ! echo "$sha  $base" | sha256sum -c --status; then
    curl -fL --retry 3 -o "$base.part" "$url"
    echo "$sha  $base.part" | sha256sum -c --status || die "checksum mismatch for $url"
    mv "$base.part" "$base"
  fi
  echo "$base verified ($sha)"
}

cmd_create() {
  local name=${1:?name} keydir=${2:?keydir}
  [[ -f "$base" ]] || die "no base image; run: $0 image"
  local free_gb
  free_gb=$(df -BG --output=avail "$pool" | tail -1 | tr -dc 0-9)
  (( free_gb >= min_free_gb )) || die "only ${free_gb}G free in $pool (need ${min_free_gb}G)"
  virsh dominfo "$name" >/dev/null 2>&1 && die "VM $name already exists"

  mkdir -p "$keydir"
  [[ -f "$keydir/id_ed25519" ]] || ssh-keygen -q -t ed25519 -N '' -C "bench-$name" -f "$keydir/id_ed25519"
  local disk="$pool/$name.qcow2" seed="$pool/$name-seed.iso" ud
  qemu-img create -q -f qcow2 -F qcow2 -b "$base" "$disk" "${VM_DISK_GB}G"
  ud=$(mktemp)
  VM_NAME=$name SSH_PUBKEY=$(cat "$keydir/id_ed25519.pub") \
    envsubst '${VM_NAME} ${SSH_PUBKEY}' <"$here/cloud-init/user-data.tmpl" >"$ud"
  cloud-localds "$seed" "$ud"
  rm -f "$ud"

  virt-install --name "$name" --import --osinfo ubuntu24.04 \
    --vcpus "$VM_VCPUS" --memory "$VM_MEMORY_MIB" --cpu host-passthrough \
    --disk "path=$disk,format=qcow2,bus=virtio" --disk "path=$seed,device=cdrom" \
    --network "network=$net,model=virtio" --graphics none --noautoconsole >/dev/null

  local ip="" i
  for i in $(seq 1 90); do
    ip=$(cmd_ip "$name" 2>/dev/null || true)
    [[ -n "$ip" ]] && break
    sleep 2
  done
  [[ -n "$ip" ]] || die "VM $name got no address"
  for i in $(seq 1 90); do
    if ssh -i "$keydir/id_ed25519" -o BatchMode=yes -o StrictHostKeyChecking=no \
         -o UserKnownHostsFile=/dev/null -o ConnectTimeout=3 -o LogLevel=ERROR \
         "bench@$ip" 'cloud-init status --wait >/dev/null; true'; then
      echo "$ip"; return 0
    fi
    sleep 2
  done
  die "VM $name ($ip) never accepted ssh"
}

cmd_ip() {
  virsh domifaddr "${1:?name}" --source lease 2>/dev/null \
    | awk '/ipv4/ {split($4,a,"/"); print a[1]; exit}'
}

cmd_destroy() {
  local name=${1:?name}
  virsh destroy "$name" >/dev/null 2>&1 || true
  virsh undefine "$name" --nvram >/dev/null 2>&1 || virsh undefine "$name" >/dev/null 2>&1 || true
  rm -f "$pool/$name.qcow2" "$pool/$name-seed.iso"
}

sub=${1:-}; shift || true
case "$sub" in
  image) cmd_image "$@" ;;
  create) cmd_create "$@" ;;
  ip) cmd_ip "$@" ;;
  destroy) cmd_destroy "$@" ;;
  *) sed -n '2,10p' "$0"; exit 2 ;;
esac
