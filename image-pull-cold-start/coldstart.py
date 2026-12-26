#!/usr/bin/env python3
"""Image pull cold start: distroless vs Alpine vs Ubuntu vs a big image, normal pull vs lazy pull (eStargz). Stdlib only.

Time from `kubectl apply` of a pod to the first HTTP 200 from the app inside it, with the image removed from the
node before every start (a cold node). Same Go app in every image. A local registry (registry:3) on the kind
network, measured unshaped and shaped to a fixed rate with tc (a registry over a real network).
  cluster "plain":  kindest/node v1.37.0 (containerd, overlayfs): distroless, alpine, ubuntu, fat
  cluster "stargz": the stargz-snapshotter kind node image (same Kubernetes): fat (normal pull) and fat-esgz (lazy)
The probe runs inside the node (bash + curl every 10 ms), so the laptop's own clock and kubectl are not in the path.

  coldstart.py [--per-start] [--runs 5] [--rates none,200mbit] [--clusters plain,stargz] [--out raw/results.jsonl] [--quick] [--dry-run]
--per-start (used for the video) makes a fresh cluster for every start. Run from this folder (mise.toml pins kind and
kubectl).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE / ".cache"
REG_IMAGE = (
    "registry:3@sha256:b16f50434f3fc0f545c4b340b166b0d80f229c027859729bff1407396d006586"
)
NODES = {
    "plain": "kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5",
    "stargz": "ghcr.io/containerd/stargz-snapshotter:0.19.1-kind@sha256:0c8a5163bfee93cc219c2d7ec2b94a051306ac8c46b59d3538d71553e64d4c6a",
}
IMAGES = {
    "plain": ["distroless", "alpine", "ubuntu", "fat"],
    "stargz": ["fat", "fat-esgz", "fat-esgz-opt"],
}
DRY = False

KIND_CFG = """kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
containerdConfigPatches:
- |-
  [plugins."io.containerd.grpc.v1.cri".registry]
    config_path = "/etc/containerd/certs.d"
nodes:
- role: control-plane
"""
HOSTS_TOML = 'server = "http://reg:5000"\n[host."http://reg:5000"]\n  capabilities = ["pull", "resolve"]\n'
STARGZ_RESOLVER = (
    '\n[[resolver.host."reg:5000".mirrors]]\nhost = "reg:5000"\ninsecure = true\n'
)

POD = """apiVersion: v1
kind: Pod
metadata: {{name: cs}}
spec:
  hostNetwork: true
  containers: [{{name: app, image: "reg:5000/cs:{tag}", imagePullPolicy: IfNotPresent, env: [{{name: PORT, value: "{port}"}}]}}]
"""

# inside the node: apply, then curl every 10 ms until 200; prints milliseconds
PROBE = r"""set -e
K="kubectl --kubeconfig /etc/kubernetes/admin.conf"
t0=$(date +%s%N)
$K apply -f /root/pod.yaml >/dev/null
until curl -sf -m 0.5 -o /dev/null http://127.0.0.1:{port}/; do sleep 0.01; done
t1=$(date +%s%N)
echo $(( (t1 - t0) / 1000000 ))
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


def node(name: str) -> str:
    return f"cs{name}-control-plane"


def nx(name: str, script: str, **kw) -> str:
    return run("docker", "exec", "-i", node(name), "bash", "-c", script, **kw)


def registry() -> None:
    """registry:3 on the kind network as reg:5000 (published on 127.0.0.1:5001 for pushes), plus a tc sidecar."""
    if run("docker", "ps", "-q", "-f", "name=^pullreg$").strip():
        return
    run("docker", "rm", "-f", "-v", "pullreg", "pullreg-tc", check=False)  # -v: the registry's anonymous volume holds every pushed image
    run(
        "docker",
        "run",
        "-d",
        "--name",
        "pullreg",
        "--network",
        "kind",
        "--network-alias",
        "reg",
        "-p",
        "127.0.0.1:5001:5000",
        REG_IMAGE,
    )
    run(
        "docker",
        "build",
        "-q",
        "-t",
        "pull-tc",
        "-f",
        str(HERE / "images/tc.Dockerfile"),
        str(HERE),
    )
    run(
        "docker",
        "run",
        "-d",
        "--name",
        "pullreg-tc",
        "--network",
        "container:pullreg",
        "--cap-add",
        "NET_ADMIN",
        "pull-tc",
        "sleep",
        "infinity",
    )


def shape(rate: str) -> None:
    run(
        "docker",
        "exec",
        "pullreg-tc",
        "tc",
        "qdisc",
        "del",
        "dev",
        "eth0",
        "root",
        check=False,
    )
    if rate != "none":
        run(
            "docker",
            "exec",
            "pullreg-tc",
            "tc",
            "qdisc",
            "add",
            "dev",
            "eth0",
            "root",
            "tbf",
            "rate",
            rate,
            "burst",
            "512kb",
            "latency",
            "100ms",
        )


def build_push() -> dict[str, int]:
    """Build and push every image; returns compressed size (bytes, sum of layers) per tag."""
    sizes = {}
    for tag in ["distroless", "alpine", "ubuntu", "fat"]:
        run(
            "docker",
            "build",
            "-q",
            "-t",
            f"localhost:5001/cs:{tag}",
            "-f",
            str(HERE / f"images/{tag}.Dockerfile"),
            str(HERE),
            timeout=1800,
        )
        run("docker", "push", "-q", f"localhost:5001/cs:{tag}", timeout=1800)
    return sizes


def reg_size(tag: str) -> int:
    """Compressed size in the registry: layers + config of the image manifest (arm64 or amd64, never an attestation)."""
    acc = "application/vnd.oci.image.index.v1+json,application/vnd.docker.distribution.manifest.list.v2+json,application/vnd.oci.image.manifest.v1+json,application/vnd.docker.distribution.manifest.v2+json"
    m = json.loads(
        run(
            "curl",
            "-fs",
            "-H",
            f"Accept: {acc}",
            f"http://127.0.0.1:5001/v2/cs/manifests/{tag}",
            check=False,
        )
        or "{}"
    )
    if "manifests" in m:
        d = next(
            x["digest"]
            for x in m["manifests"]
            if x.get("platform", {}).get("architecture") in ("arm64", "amd64")
        )
        m = json.loads(
            run(
                "curl",
                "-fs",
                "-H",
                f"Accept: {acc}",
                f"http://127.0.0.1:5001/v2/cs/manifests/{d}",
            )
        )
    return sum(x["size"] for x in m.get("layers", [])) + m.get("config", {}).get(
        "size", 0
    )


def cluster(name: str) -> None:
    kcfg = CACHE / f"kubeconfig-{name}"
    cfg = CACHE / "kind.yaml"
    cfg.write_text(KIND_CFG)
    mx(
        "kind",
        "delete",
        "cluster",
        "--name",
        f"cs{name}",
        "--kubeconfig",
        str(kcfg),
        check=False,
    )
    mx(
        "kind",
        "create",
        "cluster",
        "--name",
        f"cs{name}",
        "--image",
        NODES[name],
        "--config",
        str(cfg),
        "--kubeconfig",
        str(kcfg),
        "--wait",
        "300s",
        timeout=1200,
    )
    run("docker", "update", "--cpuset-cpus", "0-3", node(name))
    nx(
        name,
        "mkdir -p /etc/containerd/certs.d/reg:5000 && cat > /etc/containerd/certs.d/reg:5000/hosts.toml",
        inp=HOSTS_TOML,
    )
    if name == "stargz":
        nx(
            name,
            "cat >> /etc/containerd-stargz-grpc/config.toml && systemctl restart stargz-snapshotter containerd",
            inp=STARGZ_RESOLVER,
        )
        time.sleep(5)
    # the probe needs the node to be able to schedule on itself (single node: the control plane is untainted by kind)
    nx(
        name,
        "kubectl --kubeconfig /etc/kubernetes/admin.conf wait --for=condition=Ready node --all --timeout=300s && "
        "kubectl --kubeconfig /etc/kubernetes/admin.conf -n kube-system wait --for=condition=Ready pod --all --timeout=300s >/dev/null && "
        "for i in $(seq 60); do kubectl --kubeconfig /etc/kubernetes/admin.conf get sa default >/dev/null 2>&1 && break; sleep 1; done",
    )
    time.sleep(3)  # let the fresh control plane settle before the first start


def make_esgz() -> None:
    """Convert fat to eStargz inside the stargz node (ctr-remote ships in that image) and push two variants:
    fat-esgz      plain conversion (no access profile)
    fat-esgz-opt  `ctr-remote image optimize`: runs the image for 5 s and puts the files it read first, so they are prefetched
    """
    nx(
        "stargz",
        "set -e; C=ctr-remote; $C images pull --plain-http reg:5000/cs:fat >/dev/null; "
        "$C images convert --estargz --oci reg:5000/cs:fat reg:5000/cs:fat-esgz >/dev/null; "
        "$C image optimize --oci --period=5 --env PORT=18999 reg:5000/cs:fat reg:5000/cs:fat-esgz-opt >/dev/null 2>&1; "
        "for t in fat-esgz fat-esgz-opt; do $C images push --plain-http reg:5000/cs:$t >/dev/null; done; "
        "$C images rm reg:5000/cs:fat reg:5000/cs:fat-esgz reg:5000/cs:fat-esgz-opt >/dev/null",
        timeout=1800,
    )


def cold(name: str, tag: str) -> bool:
    """With --per-start the node is new, so this only drops the page cache and checks the image is not there.
    (Removing the old pod's sandbox by hand with crictl made the kubelet stall the next start by 1 to 24 s.)
    Returns True when the image is not on the node."""
    out = nx(
        name,
        "K='kubectl --kubeconfig /etc/kubernetes/admin.conf'; $K delete pod cs --ignore-not-found --wait=true >/dev/null 2>&1; "
        f"crictl rmi reg:5000/cs:{tag} >/dev/null 2>&1 || true; "
        "sync; echo 3 > /proc/sys/vm/drop_caches; "
        f"crictl inspecti reg:5000/cs:{tag} >/dev/null 2>&1 && echo STILL || echo GONE",
        check=False,
    )
    return "GONE" in out


def start(name: str, tag: str, port: int) -> dict:
    gone = cold(name, tag)
    nx(name, "cat > /root/pod.yaml", inp=POD.format(tag=tag, port=port))
    ms = int(nx(name, PROBE.format(port=port), timeout=600).strip() or 0)
    ev = nx(
        name,
        "kubectl --kubeconfig /etc/kubernetes/admin.conf get events --field-selector involvedObject.name=cs,reason=Pulled -o jsonpath='{.items[-1:].message}'",
        check=False,
    )
    m = re.search(r" in ([\d.]+)(ms|s) ", ev)
    pull = (float(m[1]) / (1000 if m[2] == "ms" else 1)) if m else None
    nx(
        name,
        "kubectl --kubeconfig /etc/kubernetes/admin.conf delete events --all >/dev/null 2>&1 || true",
        check=False,
    )
    return {"ready_s": ms / 1000, "pull_s": pull, "cold": gone, "event": ev.strip()[:200]}


def main() -> int:
    global DRY
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--rates", default="none,200mbit")
    ap.add_argument("--clusters", default="plain,stargz")
    ap.add_argument("--out", default=str(HERE / "raw/results.jsonl"))
    ap.add_argument("--keep", action="store_true")
    ap.add_argument(
        "--quick",
        action="store_true",
        help="smoke test: 1 run, no shaping (numbers do not count)",
    )
    ap.add_argument("--per-start", action="store_true", help="a fresh cluster for every start, not every run")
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

    runs, rates = (1, ["none"]) if a.quick else (a.runs, a.rates.split(","))
    port = 18080
    names = a.clusters.split(",")
    for ci, name in enumerate(names):
        if sys.platform == "darwin" and "Battery Power" in run("pmset", "-g", "batt", check=False):
            raise SystemExit("on battery: CPU throttled, plug in first")
        cluster(name)  # creates the kind network on first use
        registry()
        if ci == 0:
            build_push()
        if name == "stargz" and not reg_size("fat-esgz-opt"):
            make_esgz()  # in this first cluster; every measured run below gets a fresh one
        tags = IMAGES[name]
        emit(
            {
                "phase": "images",
                "cluster": name,
                "sizes": {t: reg_size(t) for t in tags},
                "node": NODES[name],
            }
        )
        for rate in rates:
            shape(rate)
            for r in range(1, runs + 1):
                # a fresh cluster for every run: no layer can be left in containerd's content store or in the
                # stargz snapshotter's own cache from an earlier pull (both happened with one cluster per node type)
                if not a.per_start:
                    cluster(name)
                k = (r - 1) % len(tags)
                for tag in tags[k:] + tags[:k]:
                    if a.per_start:
                        # the stargz snapshotter keeps fetching the rest of a lazy image in the background after its pod
                        # is gone, which shares the link with the next pull: a fresh node for every single start
                        cluster(name)
                    port += 1
                    emit(
                        {
                            "phase": "start",
                            "cluster": name,
                            "rate": rate,
                            "run": r,
                            "image": tag,
                            **start(name, tag, port),
                        }
                    )
        shape("none")
        if not (a.keep and ci == len(names) - 1):
            mx(
                "kind",
                "delete",
                "cluster",
                "--name",
                f"cs{name}",
                "--kubeconfig",
                str(CACHE / f"kubeconfig-{name}"),
            )
    if not a.keep:
        run("docker", "rm", "-f", "-v", "pullreg", "pullreg-tc", check=False)  # -v: the registry's anonymous volume holds every pushed image
    return 0


if __name__ == "__main__":
    sys.exit(main())
