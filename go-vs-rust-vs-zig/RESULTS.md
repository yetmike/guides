# Go vs Rust vs Zig · results

Measured 2026-12-25 00:00 to 00:28 CET on AC power (every run records `pmset`: "AC Power"), no other containers running, no other heavy jobs on the laptop.
Machine: Apple M5 laptop, Colima VM (8 vCPU, 16 GB, Linux 6.8 arm64), Docker host network. Images: bench-go (Go 1.27.5), bench-rust (Rust 1.100.0, axum 0.8.9, tokio 1.55.0), bench-zig (Zig 0.17.1, http.zig f9ee998), bench-client (wrk 4.2.0, oha 1.17.0).

Runs: 3 (medians). Server 2 pinned cores + 512 MB, client 4 other cores, loopback in the Colima VM.

| | go | rust | zig |
|---|---|---|---|
| /json max req/s (wrk, closed loop) | 262,376 (262,485, 261,833, 262,376) | 479,701 (479,844, 479,409, 479,701) | 344,423 (344,423, 394,824, 328,113) |
| /json highest rate with p99 under 10 ms (oha, open loop) | 287,000 (287,000, 287,000, 287,000) | 576,000 (576,000, 576,000, 576,000) | 314,000 (308,000, 314,000, 329,000) |
| /json p99 at 50,000 req/s (ms) | 2.15 | 1.04 | 1.29 |
| /json server CPU per request at 50,000 req/s (µs) | 18.1 (18.1, 18.1, 17.9) | 13.8 (14.1, 13.1, 13.8) | 15.5 (15.9, 15.5, 15.5) |
| /json server CPU per request at max (µs) | 7.4 | 4.2 | 5.8 |
| /json client CPU share at max (worst run) | 37% | 58% | 44% |
| /items max req/s (wrk, closed loop) | 70,800 (70,393, 70,800, 70,857) | 115,642 (65,603, 115,642, 123,784) | 172,221 (163,136, 172,221, 172,806) |
| /items highest rate with p99 under 10 ms (oha, open loop) | 70,000 (70,000, 70,000, 70,000) | 118,000 (117,000, 118,000, 122,000) | 146,000 (146,000, 137,000, 154,000) |
| /items p99 at 20,000 req/s (ms) | 1.95 | 1.36 | 1.37 |
| /items server CPU per request at 20,000 req/s (µs) | 47.0 (47.3, 47.0, 46.8) | 44.7 (45.4, 44.4, 44.7) | 41.4 (42.2, 41.3, 41.4) |
| /items server CPU per request at max (µs) | 27.5 | 16.7 | 11.6 |
| /items client CPU share at max (worst run) | 16% | 23% | 26% |
| RSS idle (MB) | 5.8 | 2.5 | 20.1 |
| Peak RSS after the run (MB) | 18.0 (19.0, 17.6, 18.0) | 10.2 (11.0, 10.2, 10.1) | 25.4 (25.0, 25.4, 25.4) |
| Threads | 6 | 3 | 67 |

Warnings: none

## Validity
- 3 runs per language, each with a fresh server; order rotated (run 1 go, rust, zig; run 2 rust, zig, go; run 3 zig, go, rust).
- Load generator: under 60% of its 4 cores in every max run. In the latency ladder, at the step where Rust /json failed (624k offered) the client used 82% of its cores and the server 100% of its two: the server was the limit, but the client was close to its own.
- Spread: Go and Rust /json within 1%. Zig /json max 328k to 395k (median 344k). Rust /items max 65.6k, 115.6k, 123.8k: run 1 is an outlier (the server sat at 84% CPU; see raw/nodelay.jsonl for the repeat with and without TCP_NODELAY).
- Errors: none in any max run; every eff run passed its SLO.
- CPU per request depends on load: at 20k req/s /items every server spends 1.7 to 3.6x more CPU per request than at its max (fewer requests per wakeup).

## Discarded
Runs on battery power (2026-12-24 22:50 to 23:03) were thrown away and are not in this folder.

## Side test: Rust with TCP_NODELAY (raw/nodelay.jsonl)

Run 01:00 to 01:21 CET, AC power, no other containers. Question: is the low Rust `/items` run (65.6k in run 1) caused by
Nagle's algorithm (axum does not set `TCP_NODELAY`; Go and http.zig do)? 3 runs each of plain `rust` and `rust-nodelay`
(`.tap_io(|tcp| tcp.set_nodelay(true))`).

| `/items` max (wrk) | run 1 | run 2 | run 3 |
|---|---|---|---|
| rust | 113,522 | 74,656 | 122,539 |
| rust-nodelay | 72,626 | 64,755 | 79,809 |

`/json` max is the same for both (472k to 481k). Answer: no. The slow mode (about 65k to 80k req/s at 84 to 89% server
CPU) shows up with and without `TCP_NODELAY`. Over all six plain Rust `/items` max runs (3 measured + 3 here), two
stalled low (65.6k, 74.7k) and four reached 113.5k to 123.8k. Cause not found. Even Rust's best run (123.8k) is
below Zig's median (172k), so the scoreboard does not change. The video says this and uses the measured
medians above, not these side runs, for every other number.
