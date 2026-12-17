#!/usr/bin/env bash
# One command for both clips on a fresh VM: prepare, clip A, clip B.
#   demo/record.sh --name take1 [--arm nebari|nebari-fixed]
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
name=take arm=nebari
while (($#)); do
  case "$1" in
    --name) name=$2; shift ;;
    --arm) arm=$2; shift ;;
    *) echo "unknown arg $1" >&2; exit 2 ;;
  esac
  shift
done
py=${DEMO_PYTHON:-$HOME/miniconda3/bin/python}
mkdir -p "$root/demo/out"
exec > >(tee -a "$root/demo/out/record-$name.log") 2>&1
echo "== prepare $name ($arm) $(date -u +%FT%TZ)"
"$root/demo/prepare.sh" --name "$name" --arm "$arm"
echo "== clip A $(date -u +%FT%TZ)"
"$py" "$root/demo/clip_a.py" --name "$name"
echo "== clip B $(date -u +%FT%TZ)"
"$py" "$root/demo/clip_b.py" --name "$name"
echo "== done $(date -u +%FT%TZ): $(ls "$root"/demo/out/clip-*.mp4 | tail -2 | tr '\n' ' ')"
