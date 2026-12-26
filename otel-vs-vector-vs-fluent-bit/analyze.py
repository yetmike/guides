#!/usr/bin/env -S uv run --python 3.13
"""Turn runs.log into numbers: analyze.py [--vm URL] [--out data.json]

Needs the lab VictoriaMetrics reachable (kubectl -n monitoring port-forward svc/victoriametrics 18428:8428).
t1 (10M-line file, null output): the agent's own line counter at 5 s resolution. Read time = from the last sample
before the counter moved to the first sample at 10M; lines/s = 10M / read time; CPU = mean of the agent container's
CPU over that time; memory = its max working set.
t2 / t2b (10k lines/s, HTTP backend that never answers, 600 s): the agent container's memory working set every
15 s, its max, the lines it read (own counter), restarts and the last termination reason (OOMKilled), and the
lines the agent itself reports as thrown away at the end of the leg (instant query, so the previous pod of the same
name is not counted): Fluent Bit output dropped records (retries exhausted), OTel memory_limiter refusals plus
exporter send failures, Vector discarded events. After an OOM kill the OTel counters restart, so its drops are not
counted for t2 (marked None).
Medians of the three rounds per agent and test. Read-only: queries only.
"""

import argparse
import json
import re
import statistics
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
T1 = re.compile(r"^t1 (\w+) round(\d+): (\S+) -> (\S+) lines=(\S+) restarts=(\d*)")
T2 = re.compile(
    r"^t2(b?) (\w+) round(\d+): (\S+) -> (\S+) read=(\S+) restarts=(\d*) last=(\S*)"
)
CAD = 'job="cadvisor-benchmark",namespace="benchmark"'
COUNT = {
    "otelcol": 'sum({__name__=~"otelcol_receiver_accepted_log_records(_total)?",pod="logs-otelcol-0"})',
    "vector": 'sum(vector_component_sent_events_total{component_id="parse",pod="logs-vector-0"})',
    "fluentbit": 'sum(fluentbit_input_records_total{name="tail.0",pod="logs-fluentbit-0"})',
}


def ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


DROP = {
    "fluentbit": 'sum(fluentbit_output_dropped_records_total{name="http.0",pod="logs-fluentbit-0"})',
    "otelcol": 'sum(otelcol_processor_memory_limiter_refused_log_records{pod="logs-otelcol-0"})'
    ' + sum(otelcol_exporter_send_failed_log_records{pod="logs-otelcol-0"}) or'
    ' sum(otelcol_exporter_send_failed_log_records{pod="logs-otelcol-0"})',
    "vector": 'sum(vector_component_discarded_events_total{pod="logs-vector-0"}) or vector(0)',
}


def instant(vm: str, q: str, t: float) -> float | None:
    url = f"{vm}/api/v1/query?" + urllib.parse.urlencode({"query": q, "time": t})
    with urllib.request.urlopen(url, timeout=30) as r:
        res = json.load(r)["data"]["result"]
    return float(res[0]["value"][1]) if res else None


def series(
    vm: str, q: str, start: float, end: float, step: int = 5
) -> list[tuple[float, float]]:
    url = f"{vm}/api/v1/query_range?" + urllib.parse.urlencode(
        {"query": q, "start": start, "end": end, "step": step}
    )
    with urllib.request.urlopen(url, timeout=30) as r:
        res = json.load(r)["data"]["result"]
    return [(float(t), float(v)) for t, v in res[0]["values"]] if res else []


def slope(pts: list[tuple[float, float]]) -> float | None:
    if len(pts) < 3:
        return None
    mt = statistics.fmean(t for t, _ in pts)
    mv = statistics.fmean(v for _, v in pts)
    den = sum((t - mt) ** 2 for t, _ in pts)
    return sum((t - mt) * (v - mv) for t, v in pts) / den if den else None


def t1(vm: str, a: str, start: float, end: float) -> dict:
    cnt = series(vm, COUNT[a], start - 30, end + 30)
    moved = [i for i, (_, v) in enumerate(cnt) if v > 0]
    full = [t for t, v in cnt if v >= 10_000_000]
    if not moved or not full:
        return {"ok": False}
    t0 = cnt[moved[0] - 1][0] if moved[0] > 0 else cnt[0][0]
    # lines/s = slope of the counter while it is between 10 % and 90 % (steady reading, no partial first/last scrape)
    mid = [(t, v) for t, v in cnt if 1_000_000 <= v <= 9_000_000]
    cpu_s = f'sum(container_cpu_usage_seconds_total{{{CAD},container="{a}",pod="logs-{a}-0"}})'
    used = series(vm, cpu_s, mid[0][0], mid[-1][0]) if len(mid) >= 2 else []
    mem = f'max(container_memory_working_set_bytes{{{CAD},container="{a}",pod="logs-{a}-0"}})'
    return {
        "ok": True,
        "secs": full[0] - t0,
        "lps": slope(mid),
        "points": len(mid),
        # CPU = CPU seconds used / wall seconds over the same steady window
        "cpu": (used[-1][1] - used[0][1]) / (used[-1][0] - used[0][0])
        if len(used) >= 2
        else None,
        "mem_max": max((v for _, v in series(vm, mem, t0, full[0])), default=None),
    }


def t2(vm: str, a: str, start: float, end: float) -> dict:
    mem = f'max(container_memory_working_set_bytes{{{CAD},container="{a}",pod="logs-{a}-0"}})'
    # skip the first 10 s: the previous leg's pod has the same name and its last sample lingers in the lookback window
    cur = [(t, v) for t, v in series(vm, mem, start, end, 15) if t - start >= 10]
    return {
        "mem_curve": [[round(t - start), round(v / 2**20)] for t, v in cur],
        "mem_max": max((v for _, v in cur), default=None),
        "mem_end": cur[-1][1] if cur else None,
        "dropped": instant(vm, DROP[a], end),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vm", default="http://localhost:18428")
    ap.add_argument("--out", type=Path, default=HERE / "data.json")
    args = ap.parse_args()
    legs = []
    for line in (HERE / "runs.log").read_text().splitlines():
        if m := T1.match(line):
            a, rnd = m[1], int(m[2])
            if rnd:
                legs.append(
                    {
                        "test": "t1",
                        "agent": a,
                        "round": rnd,
                        "from": m[3],
                        "to": m[4],
                        "restarts": m[6],
                    }
                )
                legs[-1] |= t1(args.vm, a, ts(m[3]), ts(m[4]))
        elif m := T2.match(line):
            a, rnd = m[2], int(m[3])
            if rnd:
                legs.append(
                    {
                        "test": "t2" + m[1],
                        "agent": a,
                        "round": rnd,
                        "from": m[4],
                        "to": m[5],
                        "read": float(m[6]),
                        "restarts": int(m[7] or 0),
                        "last": m[8],
                    }
                )
                legs[-1] |= t2(args.vm, a, ts(m[4]), ts(m[5]))
                if legs[-1]["last"] == "OOMKilled" or legs[-1]["restarts"]:
                    legs[-1]["dropped"] = None
    if not legs:
        sys.exit("no legs in runs.log")
    med: dict = {}
    for key in sorted({(x["test"], x["agent"]) for x in legs}):
        rs = [x for x in legs if (x["test"], x["agent"]) == key]
        row: dict = {"rounds": len(rs)}
        for k in (
            "secs",
            "lps",
            "cpu",
            "mem_max",
            "mem_end",
            "read",
            "dropped",
            "restarts",
        ):
            vals = [x[k] for x in rs if x.get(k) is not None]
            if vals:
                row[k] = statistics.median(vals)
                row[f"{k}_all"] = vals
        row["oom"] = sum(1 for x in rs if x.get("last") == "OOMKilled")
        med["/".join(key)] = row
    args.out.write_text(json.dumps({"legs": legs, "median": med}, indent=1))
    for k, row in med.items():
        print(
            k,
            json.dumps(
                {
                    a: (round(b, 3) if isinstance(b, float) else b)
                    for a, b in row.items()
                    if not a.endswith("_all")
                }
            ),
        )


if __name__ == "__main__":
    main()
