# Image pull cold start · results

Measured 2026-12-25 07:34 to 08:25 CET on the laptop (Apple M5, Colima VM aarch64, 8 vCPU, 16 GB), **on AC power**
(`pmset -g log`: "Using AC" at 07:47, 08:00 and 08:25; coldstart.py refuses to start on battery).
`python3 coldstart.py --per-start --runs 5` · raw `raw/results.jsonl` · medians `raw/summary.json` (`summarize.py`).

## Method
- One kind node (Kubernetes v1.37.0) **created fresh for every single start**, pinned to cores 0-3, so the image has never been on it (`cold: true` in every record; caches dropped before the start).
- The app is the same static Go web server in every image (`app/`). Timer: `kubectl apply` to the first HTTP 200, polled every 10 ms from inside the node. The kubelet's own "Successfully pulled image in X" is recorded as `pull`.
- Registry: `registry:3` on the kind network. "LAN" = unshaped (registry and node in the same VM, so the link is memory). "200mbit" = the registry's egress held to 200 Mbit/s with `tc tbf`.
- Lazy pull: eStargz on the stargz-snapshotter kind node (`ghcr.io/containerd/stargz-snapshotter:0.19.1-kind`, pinned by digest, same Kubernetes). "plain convert" = `ctr-remote images convert --estargz`; "optimized" = `ctr-remote image optimize` (runs the image 5 s and puts the files it read first).
- 5 starts per image and link, order rotated each run. Sizes: compressed layers + config on the registry.

## Results (median of 5; every run in brackets)
| Image | Node | Size (MB) | ready, none (s) | pull, none (s) | ready, 200mbit (s) | pull, 200mbit (s) |
|---|---|---|---|---|---|---|
| distroless | plain | 3 | 0.56 (0.56, 0.55, 0.56, 0.56, 0.57) | 0.10 | 0.64 (0.58, 0.59, 0.64, 0.64, 0.64) | 0.18 |
| Alpine | plain | 6 | 0.53 (0.53, 0.53, 0.53, 0.53, 0.51) | 0.08 | 0.78 (0.78, 0.78, 0.79, 0.78, 0.78) | 0.33 |
| Ubuntu | plain | 31 | 0.79 (0.79, 0.79, 0.78, 0.80, 0.79) | 0.33 | 2.06 (2.07, 2.06, 2.05, 2.06, 2.06) | 1.61 |
| Ubuntu + 500 MB | plain | 556 | 1.50 (1.50, 1.50, 1.48, 1.51, 1.51) | 1.04 | 24.42 (24.41, 24.42, 24.41, 24.42, 24.43) | 23.97 |
| Ubuntu + 500 MB | stargz | 556 | 1.51 (1.53, 1.51, 1.51, 1.51, 1.50) | 1.07 | 24.43 (24.44, 24.44, 24.43, 24.42, 24.42) | 23.99 |
| eStargz, plain convert | stargz | 558 | 0.52 (0.51, 0.52, 0.52, 0.52, 0.50) | 0.03 | 0.58 (0.57, 0.58, 0.58, 0.58, 0.58) | 0.03 |
| eStargz, optimized | stargz | 558 | 0.50 (0.50, 0.49, 0.50, 0.49, 0.50) | 0.04 | 0.58 (0.58, 0.57, 0.59, 0.59, 0.58) | 0.04 |

## What it says
- Every run within 0.1 s of its median: the per-start fresh node made the numbers steady.
- Fast link: every image starts in 0.5 to 1.5 s; about 0.45 s of that is Kubernetes starting the pod (ready minus pull).
- 200 Mbit/s: time follows size. 556 MB at 25 MB/s is 22 s of download alone; the fat image took 24.4 s, Ubuntu 2.06 s, distroless 0.64 s.
- Ubuntu costs 1.42 s more than distroless at 200 Mbit/s; the 500 unused MB cost 22 s more than Ubuntu.
- eStargz: both conversions start the fat image in 0.58 s at 200 Mbit/s, 42x faster than the normal pull, with the same 558 MB on the registry. The app reads only its binary, so the access profile of `optimize` changes nothing here.
- The normal image on the stargz node behaves exactly like on the plain node (24.43 vs 24.42 s): the snapshotter costs nothing for normal images.

## Caveats
- One VM on a laptop. Trust the ratios, not the absolute seconds.
- A lazy image keeps downloading the rest in the background after the app starts. In a discarded run (`raw/discarded-shared-link/`), starts that followed an eStargz start on the same node were slower (a normal pull once 48 s instead of 24 s); likely the background fetch sharing the link, not proven.
- An app that reads most of its image at start gets little from lazy pulling; ours reads 1 file.
- SOCI and Nydus were not tested (each needs its own snapshotter set up inside the kind node).
- Two earlier runs were discarded, reasons in `raw/discarded-cache/` and `raw/discarded-kubelet-stall/`.
