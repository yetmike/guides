#!/usr/bin/env -S uv run --python 3.13
"""Turn the runs in runs.log into numbers: analyze.py [--vm URL] [--out data.json]

Needs the lab VictoriaMetrics reachable (kubectl -n monitoring port-forward svc/victoriametrics 18428:8428).
For every leg it pulls 5 s series for the leg's window and groups them by load step (bench_target_rps changes
every 30 s). Per step it keeps the samples from the last 15 s (the rate window then lies inside the step):
offered ops/s (target x 2, SET+GET), achieved ops/s, GET and SET p99, errors, server CPU, loadgen CPU, server memory.
Per leg: plateau = best step's achieved ops/s; knee = achieved ops/s of the first step whose GET p99 > 5 ms
(the definition used in redis-vs-dragonfly); p99 at 100k/200k/300k offered; CPU at plateau; loadgen CPU peak.
Then the median of the three rounds per contender and test. Read-only: queries only.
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
LEG = re.compile(r"^(\w+) (t\d) p16 run(\d+): (\S+) -> (\S+)$")
MEM = re.compile(
    r"^mem (\w+) size=(\d+) rep(\d+) \S+: keys=(\d+) used_memory:(\d+) used_memory_rss:(\d+) used_memory_dataset:(\d+)"
)


def ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def query_range(vm: str, q: str, start: float, end: float) -> dict[float, float]:
    url = f"{vm}/api/v1/query_range?" + urllib.parse.urlencode(
        {"query": q, "start": start, "end": end, "step": "5s"}
    )
    with urllib.request.urlopen(url, timeout=60) as r:
        res = json.load(r)["data"]["result"]
    if not res:
        return {}
    return {float(t): float(v) for t, v in res[0]["values"] if v not in ("NaN", "+Inf")}


def leg(vm: str, db: str, start: float, end: float) -> dict:
    pod = f"vr-{db}-0"
    cad = 'job="cadvisor-benchmark",namespace="benchmark"'
    qs = {
        "target": f'max(bench_target_rps{{db="{db}"}})',
        "ok": f'sum(rate(bench_ops_total{{db="{db}",status="ok"}}[15s]))',
        "err": f'sum(rate(bench_ops_total{{db="{db}",status!="ok"}}[15s])) or vector(0)',
        "get99": f'histogram_quantile(0.99, sum by (le) (rate(bench_op_duration_seconds_bucket{{db="{db}",op="get"}}[15s])))',
        "set99": f'histogram_quantile(0.99, sum by (le) (rate(bench_op_duration_seconds_bucket{{db="{db}",op="set"}}[15s])))',
        "cpu": f'sum(rate(container_cpu_usage_seconds_total{{{cad},container="{db}",pod="{pod}"}}[15s]))',
        "lcpu": f'sum(rate(container_cpu_usage_seconds_total{{{cad},container="loadgen",pod=~"vr-loadgen-.*"}}[15s]))',
        "mem": f'max(container_memory_working_set_bytes{{{cad},container="{db}",pod="{pod}"}})',
    }
    data = {k: query_range(vm, q, start, end) for k, q in qs.items()}
    # step boundaries: where the target changes
    steps: list[dict] = []
    times = sorted(data["target"])
    cur, first = None, None
    for t in times:
        v = data["target"][t]
        if v != cur:
            if cur is not None:
                steps.append({"target": cur, "t0": first, "t1": t})
            cur, first = v, t
    if cur is not None:
        steps.append({"target": cur, "t0": first, "t1": times[-1] + 5})
    out = []
    for s in steps:
        if s["t1"] - s["t0"] < 25:  # first partial step or the stop
            continue
        win = [t for t in times if s["t1"] - 15 <= t < s["t1"]]

        def med(k: str, win: list[float] = win) -> float | None:
            vals = [data[k][t] for t in win if t in data[k]]
            return statistics.median(vals) if vals else None

        out.append(
            {
                "offered": 2 * s["target"],
                "t": s["t1"] - start,
                **{
                    k: med(k)
                    for k in ("ok", "err", "get99", "set99", "cpu", "lcpu", "mem")
                },
            }
        )
    return {"steps": out}


def summary(steps: list[dict]) -> dict:
    ok = [s for s in steps if s["ok"] is not None]
    best = max(ok, key=lambda s: s["ok"])
    knee = next((s for s in ok if (s["get99"] or 0) > 0.005), None)

    def at(load: float) -> float | None:
        near = [s for s in ok if abs(s["offered"] - load) <= 8000]
        if not near:
            return None
        s = min(near, key=lambda s: abs(s["offered"] - load))
        return (
            s["get99"] if s["ok"] >= 0.97 * s["offered"] else None
        )  # only where the server kept up

    return {
        "plateau": best["ok"],
        "cpu_at_plateau": best["cpu"],
        "knee": knee["ok"] if knee else None,
        "p99_100k": at(100000),
        "p99_200k": at(200000),
        "p99_300k": at(300000),
        "p99_400k": at(400000),
        "lcpu_max": max((s["lcpu"] or 0) for s in ok),
        "err_max": max((s["err"] or 0) for s in ok),
        "mem_max": max((s["mem"] or 0) for s in ok),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vm", default="http://localhost:18428")
    ap.add_argument("--out", type=Path, default=HERE / "data.json")
    args = ap.parse_args()
    legs, mem = [], []
    for line in (HERE / "runs.log").read_text().splitlines():
        if m := LEG.match(line):
            db, test, rnd, a, b = m.groups()
            if rnd == "0":
                continue
            r = leg(args.vm, db, ts(a), ts(b))
            r |= {"db": db, "test": test, "round": int(rnd), "from": a, "to": b}
            r["summary"] = summary(r["steps"])
            legs.append(r)
        elif m := MEM.match(line):
            db, size, rep, keys, used, rss, ds = m.groups()
            if rep != "0":
                mem.append(
                    {
                        "db": db,
                        "size": int(size),
                        "rep": int(rep),
                        "keys": int(keys),
                        "used": int(used),
                        "rss": int(rss),
                        "dataset": int(ds),
                    }
                )
    if not legs:
        sys.exit("no legs in runs.log")
    med: dict = {}
    for key in sorted({(r["test"], r["db"]) for r in legs}):
        rs = [r["summary"] for r in legs if (r["test"], r["db"]) == key]
        med["/".join(key)] = (
            {"rounds": len(rs)}
            | {
                k: (
                    statistics.median([x[k] for x in rs if x[k] is not None])
                    if any(x[k] is not None for x in rs)
                    else None
                )
                for k in rs[0]
            }
            | {"per_round": {k: [x[k] for x in rs] for k in ("plateau", "knee")}}
        )
    for key in sorted({(m["db"], m["size"]) for m in mem}):
        ms = [m for m in mem if (m["db"], m["size"]) == key]
        med[f"mem/{key[0]}/{key[1]}"] = {
            "reps": len(ms),
            **{
                k: statistics.median([m[k] for m in ms])
                for k in ("keys", "used", "rss", "dataset")
            },
        }
    args.out.write_text(json.dumps({"legs": legs, "mem": mem, "median": med}, indent=1))
    for k, v in med.items():
        print(
            k,
            json.dumps(
                {a: (round(b, 4) if isinstance(b, float) else b) for a, b in v.items()}
            ),
        )


if __name__ == "__main__":
    main()
