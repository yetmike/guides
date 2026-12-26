# Valkey 9 vs Redis 8 on equal CPU

Companion to the video **Valkey vs Redis 8**. Every setting from the benchmark is here, so you can check it and run it yourself.
If you think a setting is wrong, run it and open an issue with your numbers.

Tested: Redis 8.12.2 (`redis:8.12.2`) and Valkey 9.2.2 (`valkey/valkey:9.2.2`), the stable releases of both projects in December 2026.

| Test | Both servers |
|---|---|
| t1 · one core | 1 CPU, one thread (`io-threads 1`, the default) |
| t3 · three cores | `--io-threads 3` (main thread + 2 I/O threads), 2850m |
| mem | `DEBUG POPULATE 1000000 key <64 or 512>`, then `INFO memory` |

Workload per iteration: `SET key <512 B> EX 20`, then `GET key`, 100k keys, 256 connections, 16 commands in flight per connection.
The load generator is open-loop: it asks for a fixed rate and raises it every 30 s (+8000 iterations/s = +16k ops/s), so a server that falls behind shows up as latency.
Persistence is off on both (`--save "" --appendonly no`), `--maxmemory 512mb --maxmemory-policy allkeys-lru`.
Both servers run on the same node, one after the other (never together), with requests equal to limits (Guaranteed QoS). The order alternates every round.

## What I measured

Median of three runs per test, on three Talos VMs (4 vCPU each) on one Proxmox host with a Ryzen 7 6800H.
Read the ratios; the absolute numbers belong to this lab.

| | Redis 8.12.2 | Valkey 9.2.2 |
|---|---|---|
| t1 peak ops/s (1 CPU) | 268.0k | 267.5k |
| t1 GET p99 at 200k ops/s | 1.6 ms | 1.7 ms |
| t3 peak ops/s (io-threads 3, 2850m) | 412.4k | 425.6k |
| t3 GET p99 at 100k / 200k / 300k | 0.5 / 1.1 / 3.7 ms | 1.2 / 2.8 / 8.8 ms |
| t3 load where GET p99 crosses 5 ms | 328k | 200k |
| used_memory, 1M keys, 64 B values | 121.7 MiB | 109.4 MiB |
| used_memory, 1M keys, 512 B values | 655.8 MiB | 658.7 MiB |

- On one core neither server used its full CPU at its peak (about half), so the ceiling there is the lab (most likely
  the VM network path), the same for both.
- With io-threads, Valkey's worst run (422.6k) beat Redis's best (412.8k), and Redis had lower p99 at every load below
  its own ceiling.
- Not tested: replication, persistence, cluster mode, other value sizes or read/write mixes.

## Run it

You need a Kubernetes cluster with two nodes you can label (one for the server, one for the load generator), a Prometheus-compatible
metrics store that scrapes pods with a port named `metrics` and the kubelet's cAdvisor every 5 s (`analyze.py` expects the cAdvisor job to be
called `cadvisor-benchmark`: change `cad` at the top of `leg()` if yours differs), and a registry for the load generator image.

```bash
# 1. build the load generator (same one as ../redis-vs-dragonfly) and push it somewhere your cluster can pull from
docker build -t <registry>/redis-bench-loadgen:0.3.0 ../redis-vs-dragonfly/loadgen && docker push <registry>/redis-bench-loadgen:0.3.0

# 2. label nodes, create the benchmark namespace, apply the manifests (everything starts at 0 replicas)
SUT_NODE=<node-a> CLIENT_NODE=<node-b> LOADGEN_IMAGE=<registry>/redis-bench-loadgen:0.3.0 ./run.sh setup

# 3. one ramp (about 10 min for t1, 15 min for t3), or everything: 3 rounds of t1 + t3, then the memory test (about 3 h)
./run.sh leg valkey t1 1
./run.sh campaign

# 4. numbers: port-forward your metrics store to localhost:18428 (VictoriaMetrics or Prometheus API), then
uv run --python 3.13 analyze.py          # medians per test and contender, writes data.json
./run.sh clean                           # delete every object with bench=valkey-vs-redis8
```

`runs.log` gets one line per leg with its UTC window, and one line per memory test with `INFO memory`.
`analyze.py` groups the 5 s series by load step and keeps the last 15 s of each 30 s step (so the rate window lies inside the step).

Expected output of `./run.sh mem valkey 1` (bytes differ a little by CPU architecture and allocator build):

```
mem valkey size=64 rep1 ...: keys=1000000 used_memory:114... used_memory_rss:... used_memory_dataset:80... mem_allocator:jemalloc-5.3.0
mem valkey size=512 rep1 ...: keys=1000000 used_memory:690... used_memory_rss:... used_memory_dataset:656... mem_allocator:jemalloc-5.3.0
```

The same memory test on a laptop, no Kubernetes (tested on an arm64 Mac with Docker; output below, Redis varies by about 1 MB between runs):

```bash
docker run -d --name vr-redis redis:8.12.2 --save '' --appendonly no --enable-debug-command yes
docker run -d --name vr-valkey valkey/valkey:9.2.2 --save '' --appendonly no --enable-debug-command yes
docker exec vr-redis redis-cli DEBUG POPULATE 1000000 key 64 && docker exec vr-redis redis-cli INFO memory | grep used_memory_human
docker exec vr-valkey valkey-cli DEBUG POPULATE 1000000 key 64 && docker exec vr-valkey valkey-cli INFO memory | grep used_memory_human
docker rm -f vr-redis vr-valkey
```

```
OK
used_memory_human:121.75M
OK
used_memory_human:109.42M
```
