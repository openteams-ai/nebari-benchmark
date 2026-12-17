#!/usr/bin/env bash
# What was recorded: duration, resolution and the scene times of every clip in demo/out.
#   demo/check.sh [clip-a-<utc>]      (default: every clip)
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root/demo/out"
for mp4 in ${1:+$1.mp4} ${1:-clip-*.mp4}; do
  [[ -f "$mp4" ]] || continue
  base=${mp4%.mp4}
  wh=$(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0 "$mp4" | tr ',' 'x')
  dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$mp4"); dur=${dur%.*}
  printf '%s  %s  %d:%02d  %s\n' "$mp4" "$wh" $((dur/60)) $((dur%60)) "$(stat -c %s "$mp4" | numfmt --to=iec)"
  [[ -f "$base.times" ]] && sed 's/^/    /' "$base.times"
  [[ -f "$base.sheet.png" ]] && echo "    sheet: $base.sheet.png"
done
