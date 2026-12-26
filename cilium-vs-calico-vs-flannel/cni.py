#!/usr/bin/env python3
"""Cilium vs Calico vs Flannel on kind (one cluster per CNI, 3 rounds each). Stdlib only, drives kind/kubectl/helm via mise.

Per CNI: kind cluster (1 control plane + 2 workers, no default CNI), node containers pinned to their own cores,
CNI installed with its documented defaults (timed until every node is Ready), then per round:
  tput     iperf3, one TCP stream, 15 s, client pod on worker2 -> server pod on worker (pod IP, no Service)
  rr       fortio closed loop, 16 connections, 10 s: max HTTP requests per second
  lat      fortio at a fixed 5000 req/s, 16 connections, 15 s: p50 / p99
  policy   a NetworkPolicy that allows only the client: does an unlabelled pod get blocked? then tput + lat again
Node CPU: cgroup usage of each kind node container during the test. One JSON line per result.

  cni.py [--cni cilium,calico,flannel] [--rounds 3] [--out raw/results.jsonl] [--keep] [--dry-run]
Run from this folder (mise.toml here pins kind, kubectl, helm).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE / ".cache"  # kubeconfig, kind config, downloaded CNI plugins (git-ignored)
KCFG = CACHE / "kubeconfig"
NAME = "cnib"
NODE_IMAGE = "kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5"
CILIUM = "1.20.6"
CALICO = "v3.33.1"
CNI_PLUGINS = "v1.10.0"
# sha256 from the GitHub release assets (*.tgz.sha256), per node architecture
CNI_PLUGINS_SHA = {
    "arm64": "4f25d7f136be368746185fba6557d799cf3e1890f7556d450744ea20d300d68c",
    "amd64": "ce8603d6a1bd448efba5bd6dc44f38dce349f821aa57e1bb354b52628ebf1853",
}
PIN = {
    f"{NAME}-control-plane": "6,7",
    f"{NAME}-worker": "0,1",
    f"{NAME}-worker2": "2,3",
}
DRY = False

KIND_CFG = """kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
networking:
  disableDefaultCNI: true
  podSubnet: "10.244.0.0/16"
nodes:
- role: control-plane
- role: worker
- role: worker
"""

PODS = """apiVersion: v1
kind: Pod
metadata: {name: server, labels: {app: server}}
spec:
  nodeName: cnib-worker
  containers:
  - {name: iperf, image: cnib-tools, imagePullPolicy: Never, command: [iperf3, -s]}
  - {name: http, image: cnib-tools, imagePullPolicy: Never, command: [fortio, server, -http-port, "8080"]}
---
apiVersion: v1
kind: Pod
metadata: {name: client, labels: {app: client}}
spec:
  nodeName: cnib-worker2
  containers: [{name: c, image: cnib-tools, imagePullPolicy: Never, command: [sleep, infinity]}]
---
apiVersion: v1
kind: Pod
metadata: {name: intruder, labels: {app: other}}
spec:
  nodeName: cnib-worker2
  containers: [{name: c, image: cnib-tools, imagePullPolicy: Never, command: [sleep, infinity]}]
"""

POLICY = """apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: only-client}
spec:
  podSelector: {matchLabels: {app: server}}
  policyTypes: [Ingress]
  ingress:
  - from: [{podSelector: {matchLabels: {app: client}}}]
    ports: [{port: 5201}, {port: 8080}]
"""


def run(
    *cmd: str, inp: str | None = None, timeout: int = 900, check: bool = True
) -> str:
    if DRY:
        print("+", " ".join(cmd), file=sys.stderr)
        return ""
    r = subprocess.run(
        cmd,
        input=inp,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        cwd=HERE,
    )
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)}: {r.stderr.strip()[-2000:]}")
    return r.stdout


def mx(*cmd: str, **kw) -> str:
    return run("mise", "x", "--", *cmd, **kw)


def k(*args: str, **kw) -> str:
    return mx("kubectl", "--kubeconfig", str(KCFG), *args, **kw)


def node_cpu() -> dict[str, int]:
    out = {}
    for n in PIN:
        s = run("docker", "exec", n, "cat", "/sys/fs/cgroup/cpu.stat")
        out[n] = int(s.split()[1]) if s else 0
    return out


def footprint() -> dict:
    """working-set memory of every container on every node (crictl stats), by namespace/pod/container"""
    mem: dict[str, int] = {}
    for n in PIN:
        out = run("docker", "exec", n, "crictl", "stats", "-o", "json", check=False)
        if not out:
            continue
        for c in json.loads(out).get("stats", []):
            lab = c["attributes"].get("labels", {})
            key = f"{lab.get('io.kubernetes.pod.namespace')}/{lab.get('io.kubernetes.pod.name')}/{c['attributes']['metadata']['name']}"
            mem[key] = int(c.get("memory", {}).get("workingSetBytes", {}).get("value", 0))
    return {"mem": mem}


def cpu_delta(a: dict[str, int], b: dict[str, int]) -> dict[str, float]:
    return {
        n.replace(f"{NAME}-", ""): (b[n] - a[n]) / 1e6 for n in a
    }  # CPU seconds per node


def install(cni: str) -> None:
    if (
        cni == "cilium-kpr"
    ):  # kube-proxy replacement: the cluster is created without kube-proxy, Cilium does Services in eBPF
        mx(
            "helm",
            "--kubeconfig",
            str(KCFG),
            "install",
            "cilium",
            "cilium",
            "--repo",
            "https://helm.cilium.io",
            "--version",
            CILIUM,
            "-n",
            "kube-system",
            "--set",
            "ipam.mode=kubernetes",
            "--set",
            "image.pullPolicy=IfNotPresent",
            "--set",
            "kubeProxyReplacement=true",
            "--set",
            f"k8sServiceHost={NAME}-control-plane",
            "--set",
            "k8sServicePort=6443",
        )
    elif cni == "cilium":
        mx(
            "helm",
            "--kubeconfig",
            str(KCFG),
            "install",
            "cilium",
            "cilium",
            "--repo",
            "https://helm.cilium.io",
            "--version",
            CILIUM,
            "-n",
            "kube-system",
            "--set",
            "ipam.mode=kubernetes",
            "--set",
            "image.pullPolicy=IfNotPresent",
        )
    elif cni == "calico":
        base = (
            f"https://raw.githubusercontent.com/projectcalico/calico/{CALICO}/manifests"
        )
        k("create", "-f", f"{base}/operator-crds.yaml")
        k("create", "-f", str(HERE / "tigera-operator.yaml"))
        k(
            "wait",
            "--for=condition=Established",
            "crd/installations.operator.tigera.io",
            "--timeout=120s",
        )
        res = (
            (HERE / "calico-custom-resources.yaml")
            .read_text()
            .replace("192.168.0.0/16", "10.244.0.0/16")
        )
        k("create", "-f", "-", inp=res)
    elif cni == "flannel":
        # kind nodes ship ptp/host-local/portmap only; flannel delegates to the bridge plugin (containernetworking/plugins)
        node_arch = run("docker", "info", "--format", "{{.Architecture}}").strip()
        arch = "amd64" if node_arch in ("x86_64", "amd64") else "arm64"
        tgz = CACHE / f"cni-plugins-{arch}-{CNI_PLUGINS}.tgz"
        if not tgz.exists():
            run(
                "curl",
                "-fsSL",
                "-o",
                str(tgz),
                f"https://github.com/containernetworking/plugins/releases/download/{CNI_PLUGINS}/cni-plugins-linux-{arch}-{CNI_PLUGINS}.tgz",
            )
        if not DRY and hashlib.sha256(tgz.read_bytes()).hexdigest() != CNI_PLUGINS_SHA[arch]:
            raise SystemExit(f"checksum mismatch: {tgz}")
        for n in PIN:
            run("docker", "cp", str(tgz), f"{n}:/root/plugins.tgz")
            run(
                "docker",
                "exec",
                n,
                "tar",
                "-xzf",
                "/root/plugins.tgz",
                "-C",
                "/opt/cni/bin",
                "./bridge",
            )
        k("apply", "-f", str(HERE / "kube-flannel.yml"))


def wait_ready() -> None:
    """Every node Ready and every pod Ready, twice in a row 5 s apart (operators replace pods while they roll out)."""
    k("wait", "--for=condition=Ready", "nodes", "--all", "--timeout=600s")
    if DRY:
        return
    good, deadline = 0, time.time() + 900
    while time.time() < deadline:
        pods = json.loads(k("get", "pods", "-A", "-o", "json"))["items"]
        ready = all(
            p["status"].get("phase") == "Succeeded"
            or any(
                c["type"] == "Ready" and c["status"] == "True"
                for c in p["status"].get("conditions", [])
            )
            for p in pods
        )
        good = good + 1 if ready and pods else 0
        if good >= 2:
            return
        time.sleep(5)
    raise RuntimeError("pods not Ready after 15 min")


def iperf(ip: str) -> dict:
    a = node_cpu()
    out = k("exec", "client", "--", "iperf3", "-c", ip, "-t", "15", "-J")
    d = cpu_delta(a, node_cpu())
    if DRY:
        return {}
    j = json.loads(out)["end"]
    gbps = j["sum_received"]["bits_per_second"] / 1e9
    gb = j["sum_received"]["bytes"] / 1e9
    return {
        "gbps": gbps,
        "retrans": j["sum_sent"].get("retransmits"),
        "cpu_s": d,
        "cpu_s_per_gb": (d["worker"] + d["worker2"]) / gb,
    }


def fortio(ip: str, qps: int, secs: int) -> dict:
    a = node_cpu()
    out = k(
        "exec",
        "client",
        "--",
        "fortio",
        "load",
        "-quiet",
        "-r",
        "0.00001",
        "-qps",
        str(qps),
        "-c",
        "16",
        "-t",
        f"{secs}s",
        "-json",
        "-",
        f"http://{ip}:8080/echo",
    )
    d = cpu_delta(a, node_cpu())
    if DRY:
        return {}
    j = json.loads(out[out.index("{") :])
    p = {x["Percentile"]: x["Value"] for x in j["DurationHistogram"]["Percentiles"]}
    ok = j["RetCodes"].get("200", 0)
    return {
        "qps": j["ActualQPS"],
        "p50_ms": p.get(50) * 1e3,
        "p99_ms": p.get(99) * 1e3,
        "ok": ok,
        "count": j["DurationHistogram"]["Count"],
        "cpu_s": d,
        "cpu_ms_per_1k_req": (d["worker"] + d["worker2"]) / max(ok, 1) * 1e6,
    }


def blocked(ip: str) -> dict:
    """True when the unlabelled pod cannot reach the server (and the client still can)."""
    r_int = run(
        "mise",
        "x",
        "--",
        "kubectl",
        "--kubeconfig",
        str(KCFG),
        "exec",
        "intruder",
        "--",
        "curl",
        "-s",
        "-o",
        "/dev/null",
        "-w",
        "%{http_code}",
        "-m",
        "3",
        f"http://{ip}:8080/echo",
        check=False,
    )
    r_cli = k(
        "exec",
        "client",
        "--",
        "curl",
        "-s",
        "-o",
        "/dev/null",
        "-w",
        "%{http_code}",
        "-m",
        "3",
        f"http://{ip}:8080/echo",
    )
    return {
        "intruder_http": r_int.strip() or "timeout",
        "client_http": r_cli.strip(),
        "blocked": r_int.strip() != "200",
    }


def main() -> int:
    global DRY
    ap = argparse.ArgumentParser()
    ap.add_argument("--cni", default="cilium,cilium-kpr,calico,flannel")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--out", default=str(HERE / "raw/results.jsonl"))
    ap.add_argument(
        "--keep", action="store_true", help="keep the last cluster (debugging)"
    )
    ap.add_argument(
        "--quick",
        action="store_true",
        help="smoke test: 1 round, short tests (numbers do not count)",
    )
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    DRY = a.dry_run
    CACHE.mkdir(parents=True, exist_ok=True)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    f = None if DRY else out.open("a")

    def emit(rec: dict) -> None:
        rec["t"] = time.strftime("%H:%M:%S")
        line = json.dumps(rec)
        print(line, flush=True)
        if f:
            f.write(line + "\n")
            f.flush()

    cfg = CACHE / "kind.yaml"
    cnis = a.cni.split(",")
    for i, cni in enumerate(cnis):
        cfg.write_text(
            KIND_CFG.replace(
                "  disableDefaultCNI: true\n",
                "  disableDefaultCNI: true\n  kubeProxyMode: none\n",
            )
            if cni == "cilium-kpr"
            else KIND_CFG
        )
        power = run("pmset", "-g", "batt", check=False)
        if "Battery Power" in power:
            raise SystemExit("on battery: CPU throttled, plug in first")
        mx(
            "kind",
            "delete",
            "cluster",
            "--name",
            NAME,
            "--kubeconfig",
            str(KCFG),
            check=False,
        )
        t0 = time.time()
        mx(
            "kind",
            "create",
            "cluster",
            "--name",
            NAME,
            "--image",
            NODE_IMAGE,
            "--config",
            str(cfg),
            "--kubeconfig",
            str(KCFG),
            "--wait",
            "0s",
        )
        for n, cpus in PIN.items():
            run("docker", "update", "--cpuset-cpus", cpus, n)
        mx("kind", "load", "docker-image", "cnib-tools", "--name", NAME)
        t1 = time.time()
        install(cni)
        wait_ready()
        emit(
            {
                "phase": "install",
                "cni": cni,
                "cluster_s": t1 - t0,
                "cni_ready_s": time.time() - t1,
                "power": "AC" if "AC Power" in power else "unknown",
                "pods": k(
                    "get",
                    "pods",
                    "-A",
                    "-o",
                    "custom-columns=NS:.metadata.namespace,NAME:.metadata.name,NODE:.spec.nodeName",
                    "--no-headers",
                ).splitlines(),
            }
        )
        k("apply", "-f", "-", inp=PODS)
        k(
            "wait",
            "--for=condition=Ready",
            "pod/server",
            "pod/client",
            "pod/intruder",
            "--timeout=180s",
        )
        ip = k("get", "pod", "server", "-o", "jsonpath={.status.podIP}").strip()
        k("expose", "pod", "server", "--name", "server", "--port", "8080")
        svc = k("get", "svc", "server", "-o", "jsonpath={.spec.clusterIP}").strip()
        emit(
            {
                "phase": "pods",
                "cni": cni,
                "server_ip": ip,
                "links": [
                    x.split(": ")[1].split("@")[0]
                    for x in run(
                        "docker",
                        "exec",
                        f"{NAME}-worker",
                        "ip",
                        "-o",
                        "link",
                        "show",
                        check=False,
                    ).splitlines()
                    if ": " in x
                ],
            }
        )
        time.sleep(5 if a.quick else 30)  # let the agents settle before reading their memory
        try:
            fp = footprint()
        except Exception as e:  # noqa: BLE001 - a missing number must not stop the run
            fp = {"error": str(e)[:300]}
        emit({"phase": "footprint", "cni": cni, **fp})
        rounds = 1 if a.quick else a.rounds
        secs = 5 if a.quick else 15
        for r in range(1, rounds + 1):
            emit({"phase": "tput", "cni": cni, "round": r, **iperf(ip)})
            emit(
                {
                    "phase": "rr",
                    "cni": cni,
                    "round": r,
                    **fortio(ip, 0, 10 if not a.quick else 3),
                }
            )
            emit({"phase": "lat", "cni": cni, "round": r, **fortio(ip, 5000, secs)})
            emit(
                {
                    "phase": "rr_svc",
                    "cni": cni,
                    "round": r,
                    **fortio(svc, 0, 10 if not a.quick else 3),
                }
            )
            k("apply", "-f", "-", inp=POLICY)
            time.sleep(5)
            emit({"phase": "policy", "cni": cni, "round": r, **blocked(ip)})
            emit({"phase": "tput_pol", "cni": cni, "round": r, **iperf(ip)})
            emit({"phase": "lat_pol", "cni": cni, "round": r, **fortio(ip, 5000, secs)})
            k("delete", "networkpolicy", "only-client")
            time.sleep(3)
        if not (a.keep and i == len(cnis) - 1):
            mx("kind", "delete", "cluster", "--name", NAME, "--kubeconfig", str(KCFG))
    return 0


if __name__ == "__main__":
    sys.exit(main())
