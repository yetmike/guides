#!/usr/bin/env python3
"""ext4 vs XFS vs btrfs vs ZFS with fio. Runs INSIDE the privileged fsbench container (see run.sh).

One backing file (/back/disk.img) on a loop device with direct I/O. Per run and filesystem: wipe, mkfs with
defaults, mount, then five fio jobs (each 20 s after a 3 s ramp, O_DIRECT, caches dropped before each) and a
metadata test (create, stat, delete small files). Filesystem order rotates per run. One JSON line per result.

  fsbench.py [--runs 3] [--fs ext4,xfs,btrfs,zfs] [--size-gb 8] [--dry-run]
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

IMG = Path("/back/disk.img")
MNT = Path("/mnt/t")
POOL = "fsb"
FIO_COMMON = [
    "--direct=1",
    "--time_based",
    "--runtime=20",
    "--ramp_time=3",
    "--size=2G",
    "--refill_buffers",
    "--group_reporting",
    "--output-format=json",
    "--name=job",
    f"--filename={MNT}/fio.dat",
]
JOBS = {
    "randread4k": ["--rw=randread", "--bs=4k", "--iodepth=32", "--ioengine=libaio"],
    "randwrite4k": ["--rw=randwrite", "--bs=4k", "--iodepth=32", "--ioengine=libaio"],
    "seqread1m": ["--rw=read", "--bs=1M", "--iodepth=8", "--ioengine=libaio"],
    "seqwrite1m": ["--rw=write", "--bs=1M", "--iodepth=8", "--ioengine=libaio"],
    # database-like: one 4K write, then fsync, one at a time
    "fsync4k": [
        "--rw=randwrite",
        "--bs=4k",
        "--iodepth=1",
        "--ioengine=psync",
        "--fsync=1",
    ],
}
META_FILES = 20000
DRY = False


def sh(*cmd: str, check: bool = True) -> str:
    if DRY:
        print("+", " ".join(cmd), file=sys.stderr)
        return ""
    r = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=900)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)}: {r.stderr.strip()}")
    return r.stdout


def drop_caches() -> None:
    sh("sync")
    if not DRY:
        Path("/proc/sys/vm/drop_caches").write_text("3\n")


def make(fs: str, dev: str) -> dict:
    sh("wipefs", "-a", dev, check=False)
    MNT.mkdir(parents=True, exist_ok=True)
    info: dict = {}
    if fs in ("zfs", "zfs16k"):
        # primarycache=metadata: ZFS 2.2 serves O_DIRECT reads from its ARC; this sends data reads to the disk like the others
        sh(
            "zpool",
            "create",
            "-f",
            "-o",
            "ashift=12",
            "-O",
            "primarycache=metadata",
            "-O",
            f"mountpoint={MNT}",
            *(["-O", "recordsize=16K"] if fs == "zfs16k" else []),
            POOL,
            dev,
        )
        info["props"] = sh(
            "zfs",
            "get",
            "-H",
            "-o",
            "property,value",
            "recordsize,compression,atime,relatime,sync,primarycache",
            POOL,
        ).split("\n")
    else:
        mk = {
            "ext4": ["mkfs.ext4", "-F", "-q"],
            "xfs": ["mkfs.xfs", "-f", "-q"],
            "btrfs": ["mkfs.btrfs", "-f", "-q"],
        }[fs]
        sh(*mk, dev)
        sh("mount", dev, str(MNT))
        info["mount"] = next(
            (ln for ln in sh("cat", "/proc/mounts").splitlines() if f" {MNT} " in ln),
            "",
        )
    return info


def destroy(fs: str) -> None:
    if fs.startswith("zfs"):
        sh("zpool", "destroy", "-f", POOL, check=False)
    else:
        sh("umount", str(MNT), check=False)


def fio(job: str) -> dict:
    # a fresh file per job: random writes would otherwise fragment the file the sequential jobs read (btrfs, ZFS copy on write)
    sh("rm", "-f", f"{MNT}/fio.dat")
    drop_caches()
    out = sh("fio", *FIO_COMMON, *JOBS[job])
    if DRY:
        return {}
    j = json.loads(out[out.index("{") :])["jobs"][0]
    side = j["read"] if j["read"]["io_bytes"] > 0 else j["write"]
    lat = side["clat_ns"]["percentile"]
    res = {
        "iops": side["iops"],
        "mbps": side["bw_bytes"] / 1e6,
        "p50_us": lat["50.000000"] / 1e3,
        "p99_us": lat["99.000000"] / 1e3,
    }
    if job == "fsync4k":
        sync = j.get("sync", {}).get("lat_ns", {}).get("percentile", {})
        res["sync_p99_us"] = sync.get("99.000000", 0) / 1e3
    return res


def meta() -> dict:
    root = MNT / "meta"
    dirs = [root / f"d{i:02d}" for i in range(20)]
    data = os.urandom(4096)
    if DRY:
        return {}
    t0 = time.perf_counter()
    for d in dirs:
        d.mkdir(parents=True)
    for i in range(META_FILES):
        with open(dirs[i % 20] / f"f{i:05d}", "wb") as f:
            f.write(data)
    os.sync()
    t_create = time.perf_counter() - t0
    drop_caches()
    t0 = time.perf_counter()
    for i in range(META_FILES):
        os.stat(dirs[i % 20] / f"f{i:05d}")
    t_stat = time.perf_counter() - t0
    t0 = time.perf_counter()
    for i in range(META_FILES):
        os.unlink(dirs[i % 20] / f"f{i:05d}")
    os.sync()
    t_del = time.perf_counter() - t0
    n = META_FILES
    return {
        "create_per_s": n / t_create,
        "stat_per_s": n / t_stat,
        "delete_per_s": n / t_del,
    }


def main() -> int:
    global DRY
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--fs", default="ext4,xfs,btrfs,zfs,zfs16k")  # zfs16k: recordsize 16K, the usual database tuning
    ap.add_argument("--size-gb", type=int, default=8)
    ap.add_argument("--jobs", default=",".join(JOBS))
    ap.add_argument(
        "--quick",
        action="store_true",
        help="smoke test: 3 s jobs, 256 MB file, 2000 files (numbers do not count)",
    )
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    DRY = a.dry_run
    if a.quick:
        global META_FILES
        META_FILES = 2000
        for i, x in enumerate(FIO_COMMON):
            FIO_COMMON[i] = {
                "--runtime=20": "--runtime=3",
                "--ramp_time=3": "--ramp_time=1",
                "--size=2G": "--size=256M",
            }.get(x, x)
    fss = a.fs.split(",")
    jobs = a.jobs.split(",")

    def emit(rec: dict) -> None:
        rec["t"] = time.strftime("%H:%M:%S")
        print(json.dumps(rec), flush=True)

    if any(f.startswith("zfs") for f in fss):
        # small ARC so the 2 GB test file cannot sit in RAM; unloaded again by run.sh
        sh("modprobe", "zfs", "zfs_arc_max=536870912")
    for m in ("xfs", "btrfs"):
        if m in fss:
            sh("modprobe", m)
    if not IMG.exists() and not DRY:
        with open(IMG, "wb") as f:
            f.truncate(a.size_gb << 30)
    dev = (
        sh("losetup", "--direct-io=on", "-f", "--show", str(IMG)).strip()
        or "/dev/loopX"
    )
    emit(
        {
            "phase": "setup",
            "dev": dev,
            "kernel": os.uname().release,
            "fio": sh("fio", "--version").strip(),
            "zfs": sh("cat", "/sys/module/zfs/version", check=False).strip(),
        }
    )
    try:
        for run in range(1, a.runs + 1):
            k = (run - 1) % len(fss)
            for fs in fss[k:] + fss[:k]:
                info = make(fs, dev)
                emit({"phase": "mkfs", "run": run, "fs": fs, **info})
                for job in jobs:
                    emit({"phase": "fio", "run": run, "fs": fs, "job": job, **fio(job)})
                sh("rm", "-f", f"{MNT}/fio.dat")
                emit({"phase": "meta", "run": run, "fs": fs, **meta()})
                destroy(fs)
    finally:
        for fs in fss:
            destroy(fs)
        sh("losetup", "-d", dev, check=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
