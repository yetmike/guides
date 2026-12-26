#!/usr/bin/env bash
# run.sh [fsbench.py args]: build the fsbench image and run it privileged in the Docker VM (Colima here).
# The backing file lives in the VM at /var/tmp/fsbench/disk.img (deleted at the end).
# Results are appended to $OUT (default raw/mine.jsonl; the video's runs are in raw/results.jsonl).
# Loads the zfs, xfs and btrfs kernel modules in the VM and unloads zfs again afterwards.
set -euo pipefail
H=$(cd "$(dirname "$0")" && pwd)
OUT=${OUT:-$H/raw/mine.jsonl}
docker build -q -t fsbench "$H" >/dev/null
case " $* " in *" --dry-run "*) docker run --rm fsbench "$@"; exit 0;; esac
if pmset -g batt 2>/dev/null | grep -q "Battery Power"; then echo "on battery: CPU throttled, plug in first" >&2; exit 1; fi
mkdir -p "$(dirname "$OUT")"
docker run --rm --privileged --name fsbench --cpuset-cpus 0-3 \
  -v /lib/modules:/lib/modules:ro -v /var/tmp/fsbench:/back -v /dev:/dev \
  fsbench "$@" | tee -a "$OUT"
docker run --rm --privileged --entrypoint sh -v /lib/modules:/lib/modules:ro -v /var/tmp:/vt fsbench -c 'rm -rf /vt/fsbench; modprobe -r zfs || true'
