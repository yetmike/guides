#!/usr/bin/env -S uv run --python 3.13
"""Turn runs.log into numbers: analyze.py [--vm URL] [--out data.json]

Needs the lab VictoriaMetrics reachable (kubectl -n monitoring port-forward svc/victoriametrics 18428:8428).
Per leg (one contender, one round) it reads from runs.log: the ingest window, the agent's remote-write counters at
ingest end, disk after ingest, query latencies (querier.py RESULT), and the compressed size. From cAdvisor (5 s
scrapes) it pulls the contender container's CPU and memory working set:
  cpu_ingest  = mean CPU over the last 10 min of ingest (steady state, series already created)
  mem_end     = mean working set over the last 2 min of ingest
  mem_max     = max working set during ingest
  cpu_query   = mean CPU during the query phase (ingest keeps running)
Then the median of the three rounds per contender. Read-only: queries only.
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
LEG = re.compile(r"^(\w+) round(\d+): (\S+) -> (\S+) \(ingest end (\S+), query end (\S+)\)$")
AGENT = re.compile(r"^agent (\w+) round(\d+) \S+: (.*)$")
DISK = re.compile(r"^disk (\w+) round(\d+) ingest-end: (\d+)$")
COMP = re.compile(r"^disk (\w+) round(\d+) compressed\([^)]*\): (\d+)$")
QUERY = re.compile(r"^query (\w+) round(\d+) \S+: (\{.*\})$")
CAD = 'job="cadvisor-benchmark",namespace="benchmark"'


def ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def query_range(vm: str, q: str, start: float, end: float, step: int = 5) -> list[float]:
    url = f"{vm}/api/v1/query_range?" + urllib.parse.urlencode({"query": q, "start": start, "end": end, "step": step})
    with urllib.request.urlopen(url, timeout=30) as r:
        res = json.load(r)["data"]["result"]
    return [float(v) for _, v in res[0]["values"]] if res else []


def mean(v: list[float]) -> float | None:
    return statistics.fmean(v) if v else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vm", default="http://localhost:18428")
    ap.add_argument("--out", type=Path, default=HERE / "data.json")
    args = ap.parse_args()
    legs: dict[tuple[str, int], dict] = {}
    for line in (HERE / "runs.log").read_text().splitlines():
        for rx, kind in ((LEG, "leg"), (AGENT, "agent"), (DISK, "disk"), (COMP, "comp"), (QUERY, "query")):
            if m := rx.match(line):
                db, rnd = m[1], int(m[2])
                if rnd == 0:
                    break
                d = legs.setdefault((db, rnd), {"db": db, "round": rnd})
                if kind == "leg":
                    d |= {"from": m[3], "to": m[4], "ingest_end": m[5], "query_end": m[6]}
                elif kind == "agent":
                    d["agent"] = {k: float(v) for k, v in re.findall(r"(\w+)=(\S+)", m[3])}
                elif kind == "disk":
                    d["disk_ingest_end"] = int(m[3])
                elif kind == "comp":
                    d["disk_compressed"] = int(m[3])
                else:
                    d["query"] = json.loads(m[3])
                break
    done = [d for d in legs.values() if "from" in d]
    if not done:
        sys.exit("no finished legs in runs.log")
    for d in done:
        c = d["db"]
        pod = f"tsdb-{c}-0"
        a, e, q = ts(d["from"]), ts(d["ingest_end"]), ts(d["query_end"])
        cpu = f'sum(rate(container_cpu_usage_seconds_total{{{CAD},container="{c}",pod="{pod}"}}[30s]))'
        mem = f'max(container_memory_working_set_bytes{{{CAD},container="{c}",pod="{pod}"}})'
        d["cpu_ingest"] = mean(query_range(args.vm, cpu, e - 600, e))
        d["cpu_query"] = mean(query_range(args.vm, cpu, e + 30, q))
        d["mem_end"] = mean(query_range(args.vm, mem, e - 120, e))
        d["mem_max"] = max(query_range(args.vm, mem, a, e) or [0])
        d["mem_curve"] = query_range(args.vm, mem, a, e, 30)
        ag = d.get("agent", {})
        d["lag_s"] = ag.get("prometheus_remote_storage_highest_timestamp_in_seconds", 0) - ag.get(
            "prometheus_remote_storage_queue_highest_sent_timestamp_seconds", 0
        )
        d["samples"] = ag.get("prometheus_remote_storage_samples_total")
        d["failed"] = ag.get("prometheus_remote_storage_samples_failed_total")
    med: dict = {}
    for c in sorted({d["db"] for d in done}):
        rs = [d for d in done if d["db"] == c]
        row: dict = {"rounds": len(rs)}
        for k in ("cpu_ingest", "cpu_query", "mem_end", "mem_max", "disk_ingest_end", "disk_compressed", "lag_s", "samples", "failed"):
            vals = [d[k] for d in rs if d.get(k) is not None]
            row[k] = statistics.median(vals) if vals else None
            row[f"{k}_all"] = vals
        for qn in rs[0].get("query", {}):
            for f in ("p50", "p90", "n", "err"):
                vals = [d["query"][qn][f] for d in rs if d.get("query", {}).get(qn, {}).get(f) is not None]
                row[f"q_{qn}_{f}"] = statistics.median(vals) if vals else None
            row[f"q_{qn}_series"] = rs[0]["query"][qn].get("series")
        med[c] = row
    args.out.write_text(json.dumps({"legs": done, "median": med}, indent=1))
    for c, row in med.items():
        print(c, json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items() if not k.endswith("_all")}))


if __name__ == "__main__":
    main()
