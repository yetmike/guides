#!/usr/bin/env python3
"""Medians of bench.py runs: summarize.py [raw/results.jsonl] -> RESULTS.md table on stdout, raw/summary.json.

Every number the video shows comes from raw/summary.json (median of the runs). A run is valid when the client
used under 70% of its 4 cores during the max test (the load generator was not the bottleneck).
"""

import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
LANGS = ["go", "rust", "zig", "rust-nodelay"]  # rust-nodelay: the side test (axum + TCP_NODELAY), shown only if measured
EPS = ["json", "items"]


def med(xs: list[float]) -> float:
    return st.median(xs) if xs else float("nan")


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    src = Path(args[0]) if args else HERE / "raw/results.jsonl"
    recs = [json.loads(line) for line in src.read_text().splitlines() if line.strip()]
    by = defaultdict(list)
    for r in recs:
        by[(r["lang"], r["phase"], r.get("ep"))].append(r)
    s: dict = {"runs": len({r["run"] for r in recs}), "langs": {}}
    warn = []
    langs = [x for x in LANGS if (x, "idle", None) in by]
    for lang in langs:
        L: dict = {}
        for ep in EPS:
            mx = by[(lang, "max", ep)]
            eff = by[(lang, "eff", ep)]
            slo = by[(lang, "slo", ep)]
            for r in mx:
                if r["client_cpu_share"] > 0.7:
                    warn.append(f"{lang} {ep} run {r['run']}: client at {r['client_cpu_share']:.0%}")
                if r.get("errors") or r.get("non2xx"):
                    warn.append(f"{lang} {ep} run {r['run']}: errors {r.get('errors')} non2xx {r.get('non2xx')}")
            # latency curve: per offered rate, median p99 over the runs that reached it
            curve = defaultdict(list)
            for r in by[(lang, "ladder", ep)]:
                curve[r["rate"]].append(r["p99"])
            L[ep] = {
                "max_rps": med([r["rps"] for r in mx]),
                "max_rps_runs": [round(r["rps"]) for r in mx],
                "max_client_share": max((r["client_cpu_share"] for r in mx), default=0),
                "slo_rps": med([r["best_rate"] for r in slo]),
                "slo_runs": [r["best_rate"] for r in slo],
                "eff_rate": eff[0]["rate"] if eff else None,
                "eff_p99_ms": med([r["p99"] * 1e3 for r in eff]),
                "eff_p50_ms": med([r["p50"] * 1e3 for r in eff]),
                "eff_cpu_us": med([r["cpu_usec_per_req"] for r in eff]),
                "eff_cpu_runs": [round(r["cpu_usec_per_req"], 1) for r in eff],
                "eff_ok": all(r["ok"] for r in eff),
                "max_cpu_us": med([r["srv_cpu_usec"] / r["requests"] for r in mx if r.get("requests")]),
                "ladder": [r for r in by[(lang, "ladder", ep)]],
            }
        L["idle_rss_mb"] = med([r["VmRSS"] / 1024 for r in by[(lang, "idle", None)]])
        L["peak_rss_mb"] = med([r["VmHWM"] / 1024 for r in by[(lang, "after", None)]])
        L["peak_rss_runs"] = [round(r["VmHWM"] / 1024, 1) for r in by[(lang, "after", None)]]
        L["threads"] = med([r["Threads"] for r in by[(lang, "after", None)]])
        s["langs"][lang] = L
    s["warnings"] = warn
    dst = HERE / "raw/summary.json" if src.name == "results.jsonl" else src.with_name(src.stem + "-summary.json")
    dst.write_text(json.dumps(s, indent=1))
    g = s["langs"]
    out = [f"Runs: {s['runs']} (medians). Server 2 pinned cores + 512 MB, client 4 other cores, loopback in the Colima VM.", ""]
    out.append("| | " + " | ".join(langs) + " |")
    out.append("|---|" + "---|" * len(langs))

    def row(name: str, f) -> None:
        out.append(f"| {name} | " + " | ".join(f(g[lang]) for lang in langs) + " |")

    for ep in EPS:
        row(f"/{ep} max req/s (wrk, closed loop)", lambda x, ep=ep: f"{x[ep]['max_rps']:,.0f} ({', '.join(f'{v:,}' for v in x[ep]['max_rps_runs'])})")
        row(f"/{ep} highest rate with p99 under 10 ms (oha, open loop)", lambda x, ep=ep: f"{x[ep]['slo_rps']:,.0f} ({', '.join(f'{v:,}' for v in x[ep]['slo_runs'])})")
        row(f"/{ep} p99 at {g[langs[0]][ep]['eff_rate']:,} req/s (ms)", lambda x, ep=ep: f"{x[ep]['eff_p99_ms']:.2f}")
        row(f"/{ep} server CPU per request at {g[langs[0]][ep]['eff_rate']:,} req/s (µs)", lambda x, ep=ep: f"{x[ep]['eff_cpu_us']:.1f} ({', '.join(map(str, x[ep]['eff_cpu_runs']))})")
        row(f"/{ep} server CPU per request at max (µs)", lambda x, ep=ep: f"{x[ep]['max_cpu_us']:.1f}")
        row(f"/{ep} client CPU share at max (worst run)", lambda x, ep=ep: f"{x[ep]['max_client_share']:.0%}")
    row("RSS idle (MB)", lambda x: f"{x['idle_rss_mb']:.1f}")
    row("Peak RSS after the run (MB)", lambda x: f"{x['peak_rss_mb']:.1f} ({', '.join(map(str, x['peak_rss_runs']))})")
    row("Threads", lambda x: f"{x['threads']:.0f}")
    out.append("")
    out.append("Warnings: " + ("; ".join(warn) if warn else "none"))
    if "--brief" in sys.argv:  # medians only, short labels (fits a terminal on screen)
        rows = [("hello max req/s", lambda x: f"{x['json']['max_rps'] / 1000:.0f}k"), ("6KB max req/s", lambda x: f"{x['items']['max_rps'] / 1000:.0f}k"),
                ("hello p99<10ms", lambda x: f"{x['json']['slo_rps'] / 1000:.0f}k"), ("6KB p99<10ms", lambda x: f"{x['items']['slo_rps'] / 1000:.0f}k"),
                ("CPU/req @20k", lambda x: f"{x['items']['eff_cpu_us']:.1f}µs"), ("peak RSS", lambda x: f"{x['peak_rss_mb']:.0f}MB")]
        print(f"{'median of ' + str(s['runs']) + ' runs':18s}" + "".join(f"{x:>9s}" for x in langs[:3]))
        for name, f in rows:
            print(f"{name:18s}" + "".join(f"{f(g[x]):>9s}" for x in langs[:3]))
        return 0
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
