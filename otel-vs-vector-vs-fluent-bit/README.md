# OpenTelemetry Collector vs Vector vs Fluent Bit: speed, and what happens when the backend hangs

Companion to the video **OpenTelemetry Collector vs Vector vs Fluent Bit**. Every config from the benchmark is here,
so you can check it and run it yourself.

Tested: OpenTelemetry Collector contrib 0.167.0, Vector 0.64.0, Fluent Bit 5.2.2.

| Piece | What it does |
|---|---|
| `config/gen.sh` | writes JSON log lines of about 200 bytes (a 10M-line file, or a batch appended every second) |
| `config/otel.yaml`, `vector.yaml`, `fluent-bit.yaml` | speed test: tail the file from the start, parse JSON, discard the output |
| `config/*-t2.yaml` | outage test, default settings: send over HTTP to the backend that never answers |
| `config/*-t2b.yaml` | outage test, recommended limits: OTel `memory_limiter` (800 MiB), Fluent Bit `mem_buf_limit: 50MB`, Vector unchanged (its default buffer already blocks) |
| `config/sink.py` | the hanging backend: reads every request, never answers |
| `manifests/agents.yaml` | one StatefulSet per agent (agent 1 CPU / 1 GiB, requests = limits, plus a log generator sharing an emptyDir) and the sink |
| `run.sh` | setup, the speed test, the outage test, the 3-round campaign, clean |
| `analyze.py` | reads `runs.log`, pulls counters, CPU and memory from your metrics store, writes the medians to `data.json` |

## What I measured

Median of three runs per agent, three Talos VMs (4 vCPU each) on one Proxmox host with a Ryzen 7 6800H.

| | OTel Collector | Vector | Fluent Bit |
|---|---|---|---|
| speed: lines/s on one core | 175,553 | 145,199 | 243,335 |
| speed: CPU used | 0.92 cores | 0.98 cores | 0.31 cores |
| outage, defaults: what happened | OOMKilled, 6 restarts in 10 min | stops reading at ~20k lines | reads 5.62M lines |
| outage, defaults: lines dropped (agent's own metrics) | not countable (killed) | 0 | 4,610,000 |
| outage, defaults: memory at the end | restarting | 67 MB | 593 MB |
| outage, limits: lines accepted or read | 610,000 accepted | ~20,500 | 1,264,864 |
| outage, limits: lines dropped | 5,363,200 refused or failed | 0 | 1,011,884 |
| outage, limits: memory at the end | 968 MB | 60 MB | 123 MB |

Why: Fluent Bit retries a chunk once by default (`Retry_Limit 1`) and then discards it. The OTel filelog receiver
does not retry refused batches unless `retry_on_failure` is on. Vector's HTTP sink retries forever and its 500-event
memory buffer blocks the source, so the lines wait in the file.

Not tested: disk buffers (Fluent Bit `storage.type filesystem`, OTel `file_storage` with a persistent queue, Vector
disk buffers), outages longer than 10 minutes, log rotation during the outage (Vector would lose rotated-away lines
too), heavy transforms.

## Run it

You need a Kubernetes cluster with two nodes you can label (agent, sink), and a Prometheus-compatible metrics store
that scrapes pods with a port named `metrics` every 5 s and the kubelet's cAdvisor (`analyze.py` expects the cAdvisor
job to be called `cadvisor-benchmark`: change `CAD` at its top if yours differs). Port-forward the store to
localhost:18428 or set `VM=`.

```bash
# 1. label the nodes, create the benchmark namespace, the ConfigMap and the StatefulSets (all at 0 replicas)
SUT_NODE=<node-a> CLIENT_NODE=<node-b> ./run.sh setup

# 2. single legs, or the whole campaign (9 speed legs + 18 outage legs, about 4 h)
./run.sh t1 fluentbit 1                  # speed: 10M lines, prints lines and restarts
./run.sh t2 vector 1                     # outage, defaults, 10 min (T2_SECONDS=120 for a quick look)
./run.sh t2 otelcol 1 b                  # outage, recommended limits
./run.sh campaign                        # after a stop: T1=0 SKIP="t2:otelcol:1 t2b:otelcol:1" ./run.sh campaign

# 3. numbers
uv run --python 3.13 analyze.py          # medians per test and agent, writes data.json
./run.sh clean                           # delete every object with bench=logs
```

Expected `runs.log` lines (numbers vary by a few percent):

```
t1 fluentbit round1: ...Z -> ...Z lines=10000000 restarts=0
t2 otelcol round1: ...Z -> ...Z read=0 restarts=6 last=OOMKilled
t2b vector round1: ...Z -> ...Z read=20880 restarts=0 last=
```

Round 0 legs (`./run.sh t1 vector 0`) are ignored by `analyze.py`, so you can try things without polluting results.
