# Prometheus vs VictoriaMetrics vs Mimir on 2 cores and 3 GiB

Companion to the video **Prometheus vs VictoriaMetrics vs Mimir**. Every setting from the benchmark is here, so you can
check it and run it yourself.

Tested: Prometheus v3.17.0, VictoriaMetrics v1.159.0 (single node), Mimir 3.2.7 (monolithic), avalanche v0.7.0.

| Piece | What it does |
|---|---|
| `manifests/series.yaml` | 10 avalanche pods: 50 gauges x 1000 series each = 500,000 active series, every value changes every scrape |
| `manifests/agent.yaml` | one Prometheus in agent mode: scrapes avalanche every 15 s, remote-writes to the contender (run.sh switches the URL) |
| `manifests/contenders.yaml` | the three contenders, 2 CPU / 3 GiB with requests = limits, data on an emptyDir, a busybox sidecar for `du` |
| `local/mimir.yaml` | Mimir monolithic config: every component in one process, filesystem storage, replication factor 1, tenants off, series limit off, ingestion rate raised |
| `querier.py` | 4 threads loop over 4 PromQL queries for N seconds and print p50/p90/p99 per query (stdlib only) |
| `run.sh` | setup, one leg (fresh contender, 25 min ingest, 4 min queries, flush, `du`), the 3-round campaign, clean |
| `analyze.py` | reads `runs.log`, pulls CPU and memory from cAdvisor, writes the medians to `data.json` |

## What I measured

Median of three runs per contender, three Talos VMs (4 vCPU each) on one Proxmox host with a Ryzen 7 6800H.
25 minutes of data, so read these as "the first half hour".

| | Prometheus | VictoriaMetrics | Mimir |
|---|---|---|---|
| memory at the end of ingest | 1,400 MB | 275 MB | 1,569 MB |
| CPU while ingesting 33k samples/s | 0.31 cores | 0.06 cores | 0.21 cores |
| disk after 25 min | 278 MB | 151 MB | 703 MB |
| disk after its own flush | 184 MB | 156 MB | 190 MB |
| query loops finished in 4 min | 193 | 116 | 41 |
| count of all 500k series, p50 | 4.3 s | 7.0 s | 12.6 s |
| rate() over 30 min, p50 | 0.55 s | 0.23 s | 5.4 s |

Not measured: compaction, memory after days, Mimir scaled out with object storage (its intended setup), real metrics
(they usually compress better than avalanche's random values).

## Run it

You need a Kubernetes cluster with three nodes you can label (series, contender, writer + querier), about 3.5 GiB free
on the contender node, and a Prometheus-compatible metrics store that scrapes the kubelet's cAdvisor every 5 s
(`analyze.py` expects the job to be called `cadvisor-benchmark`: change `CAD` at its top if yours differs).

```bash
# 1. label the nodes, create the benchmark namespace, apply everything (contenders start at 0 replicas)
SERIES_NODE=<node-a> SUT_NODE=<node-b> CLIENT_NODE=<node-c> ./run.sh setup
./run.sh series                          # start the 10 avalanche pods

# 2. one leg (about 30 min), or all 9 legs (about 4.5 h)
./run.sh leg victoriametrics 1
./run.sh campaign                        # after a failed leg: SKIP="prometheus:1 victoriametrics:1" ./run.sh campaign

# 3. numbers: port-forward your metrics store to localhost:18428, then
uv run --python 3.13 analyze.py          # medians per contender, writes data.json
./run.sh clean                           # delete every object with bench=tsdb
```

Shorter test runs: `INGEST=480 QUERY=60 ./run.sh leg mimir 0` (round 0 is ignored by `analyze.py`).

`runs.log` gets, per leg: the agent's remote-write counters at ingest end (`samples_failed_total` should be 0 and the
two timestamps within a few seconds of each other, or the contender fell behind), `du` after ingest, the querier
result, the size after the contender's own flush, and the UTC window.

Expected `runs.log` lines for one VictoriaMetrics leg (numbers vary by a few percent):

```
agent victoriametrics round1 ...: ..._samples_failed_total=0 ..._samples_total=4.98e+07
disk victoriametrics round1 ingest-end: 150634854
query victoriametrics round1 ...: {"count_all": {"n": 116, "err": 0, "p50": 7.03, ...}, ...}
disk victoriametrics round1 compressed(after force_flush): 156214918
victoriametrics round1: ... -> ... (ingest end ..., query end ...)
```

Caveats: VictoriaMetrics' `/internal/force_flush` needs a POST in this version. Mimir with `replication_factor: 1` and
the in-memory ring is for a single process only; never run production like this.
