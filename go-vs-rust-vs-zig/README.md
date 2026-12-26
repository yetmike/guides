# Go vs Rust vs Zig: the same HTTP service, measured

The benchmark from the video: one tiny web service written three times, each server on 2 pinned CPU cores,
one load generator for all, 3 runs, medians.

| Folder | What |
|---|---|
| `go/` | Go 1.27.5, standard library only (`net/http`, `encoding/json`) |
| `rust/` | Rust 1.100, axum 0.8.9 on tokio 1.55, serde (`Cargo.lock` pinned) |
| `zig/` | Zig 0.17.1, http.zig (commit f9ee998, pinned with its hash in `build.zig.zon`), `std.json` |
| `rust-nodelay/` | the same Rust server with `TCP_NODELAY` set on every connection (a side test, `--langs rust,rust-nodelay`) |
| `client/` | load generators: wrk 4.2.0 (max throughput) and oha 1.17.0 (fixed rates with latency correction) |
| `bench.py` | the driver (Python 3.9+, standard library only) |
| `summarize.py` | medians of the runs -> a Markdown table and `raw/summary.json` |

Two endpoints in each server: `GET /json` returns `{"message":"Hello, World!"}`, `GET /items` builds 100 small
structs and returns them as JSON (about 6 KB).

## Needs

- Docker with at least 8 CPUs for its VM or host (the script pins the server to cores 0,1 and the client to 2-5).
  The containers use `--network host`. On Linux and Colima that works as is; Docker Desktop needs host networking
  turned on in its settings.
- Python 3.9 or newer. arm64 or amd64.
- About 15 minutes for the build, about 30 minutes for 3 runs (about 3 minutes per language per run).

## Run

```bash
docker build -t bench-go go
docker build -t bench-rust rust
docker build -t bench-zig zig
docker build -t bench-client client

# a quick look at one server
docker run -d --name try --network host bench-zig
curl -s localhost:8080/json            # {"message":"Hello, World!"}
curl -s localhost:8080/items | head -c 120
docker rm -f try

python3 bench.py --dry-run             # prints every docker command, runs nothing
python3 bench.py --runs 1 --langs zig --out raw/mine.jsonl   # a short first try: one language, about 3 minutes
python3 bench.py --runs 3 --out raw/mine.jsonl               # the real run
python3 summarize.py raw/mine.jsonl    # the table (also writes raw/mine-summary.json)
python3 summarize.py --brief           # the numbers from the video, from raw/results.jsonl
```

Always pass `--out`: without it `bench.py` appends to `raw/results.jsonl`, the file with the video's runs, and
your runs get mixed into its medians. For the TCP_NODELAY side test build the extra image first:
`docker build -t bench-rust-nodelay rust-nodelay`, then `python3 bench.py --langs rust,rust-nodelay --out raw/nodelay-mine.jsonl`.

Run it on a quiet machine: close browsers, no other containers. On a laptop, plug it in: on battery the CPU is
throttled and the numbers mean nothing (`bench.py` refuses to start on battery on macOS).

## Results from the video

Medians of 3 runs, AC power, nothing else running. Full table and validity notes: `RESULTS.md`, raw lines in `raw/`.

| Test | Go | Rust | Zig |
|---|---|---|---|
| `/json` max req/s | 262k | 480k | 344k |
| `/items` max req/s | 71k | 116k | 172k |
| `/json` highest rate with p99 < 10 ms | 287k | 576k | 314k |
| `/items` highest rate with p99 < 10 ms | 70k | 118k | 146k |
| CPU per request, `/items` at 20k req/s | 47.0 µs | 44.7 µs | 41.4 µs |
| peak RSS | 18 MB | 10 MB | 25 MB |

## What each test means

- **max**: wrk, 4 threads, 256 connections, 15 s. Closed loop: a new request goes out only when an answer comes back,
  so it finds the throughput ceiling but hides latency.
- **ladder**: oha at fixed request rates (open loop, `--latency-correction` against coordinated omission), 8 s per
  step, from 50% of that run's max up in 10% steps. The result is the highest rate where p99 stays under 10 ms, at
  least 98% of the requests arrive and 99.9% succeed.
- **eff**: every server at the same rate (50,000 req/s on `/json`, 20,000 on `/items`) for 15 s: p99 and the
  server's CPU time per request (from its cgroup).
- **memory**: resident memory of the server process idle and its peak after the run (`VmRSS`, `VmHWM`).

`summarize.py` flags any run where the client used more than 70% of its 4 cores (then the load generator, not the
server, could be the limit).

## Caveats

These numbers come from an Apple M5 laptop, inside one Linux VM, over loopback. Real servers are x86 or ARM machines
talking over a network. Use the ratios between the three, not the absolute numbers.

Rust's `/items` result jumps around: in two of six max runs (the 3 measured runs plus the 3 plain `rust` runs of the
side test) its server stalled near 65k to 75k req/s at 84 to 89% CPU; the other four reached 113.5k to 123.8k.
Setting `TCP_NODELAY` did not fix it (`raw/nodelay.jsonl`, details in `RESULTS.md`). The cause was not found.
Even Rust's best run stays below Zig's median, so the ranking on `/items` does not change. Expect the same spread
when you run it.
