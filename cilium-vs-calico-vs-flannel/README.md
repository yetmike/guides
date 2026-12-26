# Cilium vs Calico vs Flannel: four CNIs, the same pods

The benchmark from the video: a fresh kind cluster per CNI (1 control plane + 2 workers, each node pinned to 2
cores), the same server, client and "intruder" pods, 3 rounds of every test, medians.

| File | What |
|---|---|
| `mise.toml` | kind 0.33.0, kubectl 1.38.0, helm 4.3.3, pinned for this folder only |
| `Dockerfile` | `cnib-tools`: fortio 1.77.0, iperf3, curl (the image every test pod runs) |
| `cni.py` | the driver (Python 3.9+, standard library only): cluster, CNI install, pods, tests, JSON lines |
| `tigera-operator.yaml`, `calico-custom-resources.yaml` | Calico v3.33.1 (operator install, VXLANCrossSubnet) |
| `kube-flannel.yml` | Flannel v0.29.0 manifest |
| `summarize.py` | medians -> a Markdown table and `raw/summary.json` (`--brief` for a short table) |
| `RESULTS.md`, `raw/` | the numbers from the video |

Cilium 1.20.6 is installed with Helm (defaults), and a second time with `kubeProxyReplacement=true` on a cluster
without kube-proxy.

## Needs

- Docker with at least 8 CPUs and 8 GB of memory for its VM or host. arm64 or amd64.
- [mise](https://mise.jdx.dev) for the pinned tools (`mise trust && mise install` in this folder). `cni.py` calls
  every tool through `mise x --`, so mise is required; the tools do not need to be on your PATH.
- Python 3.9 or newer.
- Internet access during the run: the kind node image, the Cilium Helm chart, Calico's CRDs and the CNI plugins
  (for Flannel, sha256-checked) are downloaded.
- About 30 minutes for all four CNIs (the video's run took 25).

## Run

```bash
mise trust && mise install
docker build -t cnib-tools .
python3 cni.py --dry-run               # prints every command, runs nothing (about a minute per CNI: it keeps the waits)
python3 cni.py --cni flannel --quick --out raw/quick.jsonl   # smoke test, about 2 minutes (numbers do not count)
python3 cni.py --out raw/mine.jsonl    # the real run, all four CNIs
python3 summarize.py raw/mine.jsonl --brief   # your medians (full table without --brief)
python3 summarize.py --brief           # the numbers from the video, from raw/results.jsonl
```

Always pass `--out`: without it `cni.py` appends to `raw/results.jsonl`, the file with the video's runs, and your
runs get mixed into its medians.

`cni.py` deletes the cluster after each CNI (`--keep` leaves the last one running). Its kubeconfig lives in
`.cache/`, never in `~/.kube/config`. If a run stops with an error, the cluster stays; remove it with
`mise x -- kind delete cluster --name cnib`. On a laptop, plug it in: `cni.py` refuses to start on battery on macOS.

## What each test means

- Throughput: one iperf3 TCP stream from the client pod to the server pod on the other worker, 15 s.
- Requests: fortio, 16 connections, as fast as possible, 10 s, pod IP; then the same through a ClusterIP Service.
- Latency: fortio at a fixed 5,000 requests/s for 15 s, p50 and p99.
- NetworkPolicy: a policy that lets only `app=client` reach the server; the unlabelled `intruder` pod must get no
  answer. Throughput and latency are measured again with the policy on.
- Memory: working set of the networking pods (CNI agents, operators, kube-proxy) on all nodes, from `crictl stats`,
  30 s after the CNI is Ready.

## Results from the video

| Test | Cilium | Cilium, no kube-proxy | Calico | Flannel |
|---|---|---|---|---|
| Pod to pod (Gbit/s) | 60.0 | 59.5 | 61.6 | 59.0 |
| HTTP requests/s | 157k | 156k | 156k | 154k |
| Via a Service (req/s) | 157k | 156k | 153k | 152k |
| p99 at 5,000 req/s | 474 µs | 448 µs | 545 µs | 571 µs |
| Policy blocks the intruder | yes | yes | yes | no (HTTP 200) |
| Networking memory (MiB) | 635 | 741 | 692 | 71 |

Flannel's README says `flanneld` does not enforce network policies by itself; its Helm chart has a `netpol.enabled`
option that adds a policy controller. This test uses the plain manifest.

## Caveats

- All nodes are containers on one Linux machine: pod to pod traffic never leaves one kernel, so 60 Gbit/s is memory
  speed, far above a real network. This compares the datapaths (eBPF, iptables, VXLAN), not real NICs. Compare the
  four with each other, not with your production cluster.
- Every CNI runs with its documented defaults. Calico's default `VXLANCrossSubnet` sends traffic between nodes on
  one subnet without a tunnel, while Cilium and Flannel use VXLAN, so on a real network the encapsulation cost would
  matter more than here.
- Memory is one reading per CNI, 30 s after it was Ready. Calico's number includes everything its operator installs
  (calico-node, typha, apiserver, kube-controllers, goldmane, whisker, CSI driver).
- Flannel's policy result is the plain manifest without a policy controller (see above), not a bug in Flannel.
