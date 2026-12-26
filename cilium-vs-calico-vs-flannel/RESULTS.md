# Cilium vs Calico vs Flannel: results

Measured 2026-12-25 03:34 to 03:59 CET, one kind cluster per CNI (1 control plane + 2 workers, each node pinned to
2 cores), 3 rounds of every test per cluster, medians. Power: AC (`cni.py` records it per cluster: AC for all four;
`pmset -g log` shows no switch to battery). No other heavy job ran on the laptop at the same time.
Kubernetes v1.37.0 (kindest/node pinned by digest), Cilium 1.20.6 (Helm, defaults: VXLAN tunnel), Cilium with
kube-proxy replacement (`kubeProxyReplacement=true`, no kube-proxy), Calico v3.33.1 (tigera operator,
VXLANCrossSubnet: no tunnel between nodes on the same subnet), Flannel v0.29.0 (VXLAN). Server and client pods on
different workers. Tools: iperf3 3.18, fortio 1.77.0.

Medians of the rounds (runs in brackets).

| Test | cilium | cilium-kpr | calico | flannel |
|---|---|---|---|---|
| CNI install to all pods Ready (s, one per cluster) | 37 (37) | 43 (43) | 67 (67) | 32 (32) |
| Pod to pod, one TCP stream (Gbit/s) | 60.0 (60.0, 60.2, 59.6) | 59.5 (59.5, 59.5, 59.2) | 61.6 (61.4, 61.6, 62.1) | 59.0 (59.4, 58.6, 59.0) |
| Node CPU per GB moved (CPU s) | 0.222 (0.222, 0.221, 0.224) | 0.227 (0.228, 0.227, 0.227) | 0.230 (0.230, 0.231, 0.230) | 0.230 (0.229, 0.232, 0.230) |
| HTTP requests/s, 16 connections, closed loop | 157,111 (157,111, 160,049, 155,817) | 155,959 (159,017, 155,959, 155,438) | 156,165 (156,165, 155,778, 156,437) | 153,606 (150,793, 154,555, 153,606) |
| Node CPU per 1000 requests (ms) | 15.4 (15.5, 15.3, 15.4) | 15.7 (15.7, 15.7, 15.7) | 15.7 (15.7, 15.7, 15.8) | 15.7 (15.8, 15.7, 15.7) |
| Same through a ClusterIP Service (req/s) | 157,323 (158,201, 157,323, 155,444) | 155,730 (155,730, 155,646, 156,631) | 153,049 (153,049, 152,868, 155,119) | 152,123 (152,150, 151,004, 152,123) |
| Node CPU per 1000 requests via the Service (ms) | 15.5 (15.5, 15.5, 15.6) | 15.8 (15.8, 15.7, 15.8) | 16.0 (16.0, 16.1, 16.0) | 15.9 (15.8, 15.9, 15.9) |
| p50 at 5000 req/s (ms) | 0.126 (0.126, 0.127, 0.123) | 0.122 (0.122, 0.122, 0.118) | 0.131 (0.134, 0.131, 0.131) | 0.142 (0.144, 0.142, 0.139) |
| p99 at 5000 req/s (ms) | 0.474 (0.477, 0.474, 0.459) | 0.448 (0.448, 0.467, 0.444) | 0.545 (0.567, 0.538, 0.545) | 0.571 (0.571, 0.575, 0.564) |
| With a NetworkPolicy: one TCP stream (Gbit/s) | 60.0 (60.0, 59.7, 60.1) | 59.4 (59.1, 59.4, 59.4) | 61.3 (62.0, 61.3, 61.3) | 58.8 (58.8, 59.0, 58.8) |
| With a NetworkPolicy: p99 at 5000 req/s (ms) | 0.450 (0.453, 0.450, 0.449) | 0.464 (0.464, 0.465, 0.437) | 0.565 (0.565, 0.572, 0.555) | 0.556 (0.572, 0.554, 0.556) |
| Unlabelled pod blocked by the policy | yes (HTTP 000, 000, 000) | yes (HTTP 000, 000, 000) | yes (HTTP 000, 000, 000) | NO (HTTP 200, 200, 200) |
| Networking pods memory, 3 nodes (MiB, working set) | 635 | 741 | 692 | 71 |

## Points (the video's scoreboard)

Rule: results within 5% of the best share the point (lower is better for latency and memory).

| Test | Point | Why |
|---|---|---|
| Pod to pod throughput | all four | 59.0 to 61.6 Gbit/s (4.2%) |
| HTTP requests/s, pod to pod | all four | 153.6k to 157.1k (2.2%) |
| HTTP requests/s through a Service | all four | 152.1k to 157.3k (3.3%) |
| p99 at 5000 req/s | Cilium without kube-proxy | 0.448 ms; Cilium 0.474 (+5.8%), Calico 0.545, Flannel 0.571 |
| NetworkPolicy enforced | Cilium, Cilium without kube-proxy, Calico | Flannel let the unlabelled pod through (HTTP 200, all 3 rounds) |
| Networking memory | Flannel | 71 MiB vs 635 to 741 MiB |

Total: Cilium without kube-proxy 5, Cilium 4, Calico 4, Flannel 4.

## Not scored

- Install time (one cluster each, so one sample): Flannel 32 s, Cilium 37 s, Cilium without kube-proxy 43 s, Calico 67 s.
- Memory comes from one reading (`crictl stats` working set, 30 s after the CNI was Ready). Calico's number includes
  everything its operator installs (calico-node, typha, apiserver, kube-controllers, goldmane, whisker, CSI driver).

## Caveats

All three nodes are containers on one Linux VM on a laptop: pod to pod traffic never leaves one kernel, so 60 Gbit/s
is memory speed. A real network adds latency and caps throughput; the encapsulation cost would matter more there.
