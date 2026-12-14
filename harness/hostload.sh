#!/usr/bin/env bash
# Sample host load every 10 s into a CSV until killed. Usage: hostload.sh <out.csv>
set -u
out=${1:?out.csv}
echo "utc,load1,load5,mem_avail_mib,running_vms" >"$out"
while :; do
  read -r l1 l5 _ </proc/loadavg
  mem=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
  vms=$(virsh -c qemu:///system list --name 2>/dev/null | grep -c . || true)
  echo "$(date -u +%FT%TZ),$l1,$l5,$mem,$vms" >>"$out"
  sleep 10
done
