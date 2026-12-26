#!/usr/bin/env python3
"""Medians of fsbench.py runs: summarize.py [raw/results.jsonl] -> RESULTS table on stdout, raw/summary.json."""

import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
FS = ["ext4", "xfs", "btrfs", "zfs", "zfs16k"]
JOBS = [
    ("randread4k", "iops", "Random read 4K, QD32 (IOPS)"),
    ("randwrite4k", "iops", "Random write 4K, QD32 (IOPS)"),
    ("seqread1m", "mbps", "Sequential read 1M (MB/s)"),
    ("seqwrite1m", "mbps", "Sequential write 1M (MB/s)"),
    ("fsync4k", "iops", "4K write + fsync, one at a time (IOPS)"),
    ("fsync4k", "sync_p99_us", "fsync p99 (µs)"),
]
META = [("cycle_per_s", "Small files, whole cycle (operations/s)"), ("create_per_s", "Create 20k small files (files/s)"), ("stat_per_s", "Stat them, cold cache (files/s)"), ("delete_per_s", "Delete them (files/s)")]


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    src = Path(args[0]) if args else HERE / "raw/results.jsonl"
    recs = [json.loads(x) for x in src.read_text().splitlines() if x.startswith("{")]
    by = defaultdict(list)
    for r in recs:
        if r["phase"] == "fio":
            by[(r["fs"], r["job"])].append(r)
        elif r["phase"] == "meta":
            # the whole small-file cycle: 3 x N operations (create, stat, delete) over their total time
            r["cycle_per_s"] = 3 / (1 / r["create_per_s"] + 1 / r["stat_per_s"] + 1 / r["delete_per_s"])
            by[(r["fs"], "meta")].append(r)
    fss = [f for f in FS if (f, "meta") in by]
    s: dict = {"runs": len({r.get("run") for r in recs if r.get("run")}), "fs": {}}
    for f in fss:
        d = {}
        for job, key, _ in JOBS:
            vals = [r[key] for r in by[(f, job)]]
            d[f"{job}.{key}"] = {"median": st.median(vals), "runs": [round(v, 1) for v in vals],
                                 "spread": (max(vals) - min(vals)) / st.median(vals) if vals and st.median(vals) else 0}
        for key, _ in META:
            vals = [r[key] for r in by[(f, "meta")]]
            d[f"meta.{key}"] = {"median": st.median(vals), "runs": [round(v) for v in vals],
                                "spread": (max(vals) - min(vals)) / st.median(vals) if vals else 0}
        s["fs"][f] = d
    setup = next((r for r in recs if r["phase"] == "setup"), {})
    s["setup"] = setup
    dst = HERE / "raw/summary.json" if src.name == "results.jsonl" else src.with_name(src.stem + "-summary.json")
    dst.write_text(json.dumps(s, indent=1))
    if "--brief" in sys.argv:  # medians only, short labels (fits a terminal on screen)
        rows = [("rand read 4K IOPS", "randread4k.iops", lambda x: f"{x / 1000:.0f}k"), ("rand write 4K IOPS", "randwrite4k.iops", lambda x: f"{x / 1000:.0f}k"),
                ("seq read GB/s", "seqread1m.mbps", lambda x: f"{x / 1000:.1f}"), ("seq write GB/s", "seqwrite1m.mbps", lambda x: f"{x / 1000:.1f}"),
                ("write+fsync IOPS", "fsync4k.iops", lambda x: f"{x:,.0f}"), ("small files ops/s", "meta.cycle_per_s", lambda x: f"{x / 1000:.0f}k")]
        print(f"{'median of ' + str(s['runs']) + ' runs':20s}" + "".join(f"{f:>8s}" for f in fss))
        for name, k, fmt in rows:
            print(f"{name:20s}" + "".join(f"{fmt(s['fs'][f][k]['median']):>8s}" for f in fss))
        return 0
    out = [f"Runs: {s['runs']} (medians; runs in brackets). Kernel {setup.get('kernel')}, {setup.get('fio')}, ZFS {setup.get('zfs')}.", ""]
    out.append("| Test | " + " | ".join(fss) + " |")
    out.append("|---|" + "---|" * len(fss))
    for job, key, label in JOBS:
        out.append(f"| {label} | " + " | ".join(f"{s['fs'][f][f'{job}.{key}']['median']:,.0f} ({', '.join(f'{v:,.0f}' for v in s['fs'][f][f'{job}.{key}']['runs'])})" for f in fss) + " |")
    for key, label in META:
        out.append(f"| {label} | " + " | ".join(f"{s['fs'][f][f'meta.{key}']['median']:,.0f} ({', '.join(f'{v:,}' for v in s['fs'][f][f'meta.{key}']['runs'])})" for f in fss) + " |")
    wide = [f"{f} {k} {v['spread']:.0%}" for f in fss for k, v in s["fs"][f].items() if v["spread"] > 0.2]
    out += ["", "Spread over 20% (max-min / median): " + ("; ".join(wide) if wide else "none")]
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
