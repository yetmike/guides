#!/usr/bin/env python3
"""Query load generator for the TSDB benchmark (stdlib only, runs in python:3.13-alpine).

querier.py BASE_URL SECONDS [WORKERS]   e.g. http://tsdb-mimir:9009/prometheus 300 4
Each worker loops over the same four PromQL queries (instant and range, through the Prometheus HTTP API that all three
contenders serve) for SECONDS, then the process prints one JSON line: per query count, errors, p50/p90/p99 seconds and
the number of series in the last answer (so the three contenders can be checked for the same result).
Query time is "now" for every request; VictoriaMetrics gets nocache=1 so its result cache does not answer repeats.
"""

import json
import statistics
import sys
import threading
import time
import urllib.parse
import urllib.request

QUERIES = {
    # touches every series (all 50 gauge names x 10 pods x 1000 series)
    "count_all": ("query", 'count({__name__=~"avalanche_gauge_metric_mmmmm_0_.*"})', None),
    # one metric name across all pods (10k series), aggregated, 30 min range at 30 s steps
    "sum_rate_30m": ("query_range", "sum by (instance) (rate(avalanche_gauge_metric_mmmmm_0_1[5m]))", 1800),
    # one metric name, grouped by a label, instant
    "sum_by_label": ("query", "sum by (series_id) (avalanche_gauge_metric_mmmmm_0_2)", None),
    # a needle: series_id 7 of each pod (10 series), max over 30 min
    "few_series_30m": ("query", 'max_over_time(avalanche_gauge_metric_mmmmm_0_3{series_id="7"}[30m])', None),
}


def main() -> None:
    base, secs = sys.argv[1], float(sys.argv[2])
    workers = int(sys.argv[3]) if len(sys.argv) > 3 else 4
    extra = {"nocache": "1"} if ":8428" in base else {}
    lat: dict[str, list[float]] = {k: [] for k in QUERIES}
    errs: dict[str, int] = dict.fromkeys(QUERIES, 0)
    series: dict[str, int] = {}
    lock = threading.Lock()
    stop = time.time() + secs

    def run() -> None:
        while time.time() < stop:
            for name, (kind, q, rng) in QUERIES.items():
                now = time.time()
                p = {"query": q, **extra}
                if kind == "query":
                    p["time"] = f"{now:.3f}"
                else:
                    p |= {"start": f"{now - rng:.3f}", "end": f"{now:.3f}", "step": "30"}
                url = f"{base}/api/v1/{kind}?" + urllib.parse.urlencode(p)
                t0 = time.perf_counter()
                try:
                    with urllib.request.urlopen(url, timeout=60) as r:
                        body = json.load(r)
                    ok = body.get("status") == "success"
                except Exception:  # noqa: BLE001 - any failure counts as an error
                    ok, body = False, {}
                dt = time.perf_counter() - t0
                with lock:
                    if ok:
                        lat[name].append(dt)
                        series[name] = len(body["data"]["result"])
                    else:
                        errs[name] += 1

    ts = [threading.Thread(target=run) for _ in range(workers)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()

    def q(v: list[float], p: float) -> float | None:
        if len(v) < 2:
            return v[0] if v else None
        return statistics.quantiles(v, n=100, method="inclusive")[int(p) - 1]

    out = {
        name: {"n": len(v), "err": errs[name], "p50": q(v, 50), "p90": q(v, 90), "p99": q(v, 99), "series": series.get(name)}
        for name, v in lat.items()
    }
    print("RESULT " + json.dumps(out), flush=True)


if __name__ == "__main__":
    main()
