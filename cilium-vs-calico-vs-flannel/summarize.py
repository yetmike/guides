#!/usr/bin/env python3
"""Medians of cni.py rounds: summarize.py [raw/results.jsonl] -> RESULTS table on stdout, raw/summary.json."""

import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
CNIS = ["cilium", "cilium-kpr", "calico", "flannel"]
ROWS = [
    (
        "install",
        "cni_ready_s",
        "CNI install to all pods Ready (s, one per cluster)",
        "{:.0f}",
    ),
    ("tput", "gbps", "Pod to pod, one TCP stream (Gbit/s)", "{:.1f}"),
    ("tput", "cpu_s_per_gb", "Node CPU per GB moved (CPU s)", "{:.3f}"),
    ("rr", "qps", "HTTP requests/s, 16 connections, closed loop", "{:,.0f}"),
    ("rr", "cpu_ms_per_1k_req", "Node CPU per 1000 requests (ms)", "{:.1f}"),
    ("rr_svc", "qps", "Same through a ClusterIP Service (req/s)", "{:,.0f}"),
    (
        "rr_svc",
        "cpu_ms_per_1k_req",
        "Node CPU per 1000 requests via the Service (ms)",
        "{:.1f}",
    ),
    ("lat", "p50_ms", "p50 at 5000 req/s (ms)", "{:.3f}"),
    ("lat", "p99_ms", "p99 at 5000 req/s (ms)", "{:.3f}"),
    ("tput_pol", "gbps", "With a NetworkPolicy: one TCP stream (Gbit/s)", "{:.1f}"),
    ("lat_pol", "p99_ms", "With a NetworkPolicy: p99 at 5000 req/s (ms)", "{:.3f}"),
]


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    src = Path(args[0]) if args else HERE / "raw/results.jsonl"
    recs = [json.loads(x) for x in src.read_text().splitlines() if x.startswith("{")]
    by = defaultdict(list)
    for r in recs:
        by[(r["cni"], r["phase"])].append(r)
    cnis = [c for c in CNIS if (c, "install") in by]
    s: dict = {"cni": {}}
    for c in cnis:
        d = {}
        for ph, key, _, _ in ROWS:
            vals = [r[key] for r in by[(c, ph)]]
            d[f"{ph}.{key}"] = {
                "median": st.median(vals) if vals else None,
                "runs": vals,
            }
        pol = by[(c, "policy")]
        d["blocked"] = {
            "median": all(r["blocked"] for r in pol) if pol else None,
            "runs": [r["intruder_http"] for r in pol],
        }
        # memory of the networking pods on all 3 nodes (CNI agents + operators + kube-proxy), working set, MiB
        fp = next((r for r in by[(c, "footprint")] if "mem" in r), None)
        if fp:
            def net(key: str) -> bool:
                ns, pod = key.split("/")[:2]
                return ns in ("calico-system", "calico-apiserver", "tigera-operator", "kube-flannel") or (
                    ns == "kube-system" and pod.startswith(("cilium", "kube-proxy", "hubble")))
            parts = {k: v for k, v in fp["mem"].items() if net(k)}
            d["net_mem_mib"] = {"median": sum(parts.values()) / 2**20, "runs": [sum(parts.values()) / 2**20], "parts": {k: round(v / 2**20, 1) for k, v in parts.items()}}
        d["links"] = next((r.get("links") for r in by[(c, "pods")]), None)
        s["cni"][c] = d
    (HERE / "raw/summary.json").write_text(json.dumps(s, indent=1))
    mem_row = "| Networking pods memory, 3 nodes (MiB, working set) | " + " | ".join(
        f"{s['cni'][c]['net_mem_mib']['median']:.0f}" if "net_mem_mib" in s["cni"][c] else "-" for c in cnis) + " |"
    out = [
        "Medians of the rounds (runs in brackets).",
        "",
        "| Test | " + " | ".join(cnis) + " |",
        "|---|" + "---|" * len(cnis),
    ]
    for ph, key, label, fmt in ROWS:
        cells = []
        for c in cnis:
            v = s["cni"][c][f"{ph}.{key}"]
            cells.append(
                f"{fmt.format(v['median'])} ({', '.join(fmt.format(x) for x in v['runs'])})"
                if v["median"] is not None
                else "-"
            )
        out.append(f"| {label} | " + " | ".join(cells) + " |")
    out.append(
        "| Unlabelled pod blocked by the policy | "
        + " | ".join(
            f"{'yes' if s['cni'][c]['blocked']['median'] else 'NO'} (HTTP {', '.join(s['cni'][c]['blocked']['runs'])})"
            for c in cnis
        )
        + " |"
    )
    out.append(mem_row)
    if "--brief" in sys.argv:  # medians only, short labels (fits a terminal on screen)
        nm = {"cilium": "cilium", "cilium-kpr": "no-kpx", "calico": "calico", "flannel": "flannel"}
        g = s["cni"]
        rows = [("pod-pod Gbit/s", lambda d: f"{d['tput.gbps']['median']:.1f}"), ("req/s", lambda d: f"{d['rr.qps']['median'] / 1000:.0f}k"),
                ("req/s via Service", lambda d: f"{d['rr_svc.qps']['median'] / 1000:.0f}k"), ("p99 @5k req/s", lambda d: f"{d['lat.p99_ms']['median'] * 1000:.0f}µs"),
                ("policy blocks", lambda d: "yes" if d["blocked"]["median"] else "NO"), ("net memory MiB", lambda d: f"{d['net_mem_mib']['median']:.0f}")]
        print(f"{'median of 3':18s}" + "".join(f"{nm[c]:>9s}" for c in cnis))
        for name, f in rows:
            print(f"{name:18s}" + "".join(f"{f(g[c]):>9s}" for c in cnis))
        return 0
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
