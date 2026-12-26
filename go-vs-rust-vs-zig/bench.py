#!/usr/bin/env python3
"""Go vs Rust vs Zig HTTP benchmark (stdlib only, drives Docker).

Per run and language a fresh server container (2 pinned cores, 512 MB), a client container on 4 other cores:
  1. warm-up: wrk 5 s
  2. max:     wrk -t4 -c256 15 s per endpoint (closed loop, throughput ceiling)
  3. eff:     oha at the same fixed rate for every language, 15 s: server CPU microseconds per request, p99
  4. ladder:  oha open loop with latency correction, 8 s steps from 50% of this run's max, +10% of max per step,
              until a step fails the SLO (p99 > 10 ms, achieved < 98% of target, or success < 99.9%)
  5. memory:  VmRSS idle, VmHWM (peak RSS) after the run
Languages rotate order per run. Raw results: one JSON line per measurement.

  bench.py [--runs 3] [--out results.jsonl] [--dry-run]
Run it on a quiet machine: nothing else running, on AC power.
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

LANGS = ["go", "rust", "zig"]
ENDPOINTS = ["json", "items"]
EFF_RATE = {"json": 50000, "items": 20000}  # well under every contender's max
SRV = ["--network", "host", "--cpuset-cpus", "0,1", "--cpus", "2", "--memory", "512m"]
CLI = ["--network", "host", "--cpuset-cpus", "2-5", "--cpus", "4"]
URL = "http://127.0.0.1:8080/"
SLO_P99 = 0.010
DRY = False


def sh(cmd: list[str], timeout: int = 120) -> str:
    if DRY:
        print("+", " ".join(cmd))
        return ""
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)}: {r.stderr.strip()}")
    return r.stdout


def cg_cpu() -> int:
    out = sh(["docker", "exec", "bench-srv", "cat", "/sys/fs/cgroup/cpu.stat"])
    return int(out.split()[1]) if out else 0  # usage_usec


def proc_status() -> dict[str, int]:
    out = sh(["docker", "exec", "bench-srv", "cat", "/proc/1/status"])
    res = {}
    for line in out.splitlines():
        k, _, v = line.partition(":")
        if k in ("VmRSS", "VmHWM", "Threads"):
            res[k] = int(v.split()[0])
    return res


def start(lang: str) -> None:
    sh(["docker", "rm", "-f", "bench-srv"])
    sh(["docker", "run", "-d", "--name", "bench-srv", *SRV, f"bench-{lang}"])
    for _ in range(50):
        try:
            sh(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--network",
                    "host",
                    "bench-client",
                    "curl",
                    "-fs",
                    URL + "json",
                ]
            )
            return
        except RuntimeError:
            time.sleep(0.2)
    raise RuntimeError(f"{lang} server did not start")


CLIENT_CPU = "a=$(head -1 /sys/fs/cgroup/cpu.stat | cut -d' ' -f2); {cmd}; b=$(head -1 /sys/fs/cgroup/cpu.stat | cut -d' ' -f2); echo CLIENTCPU $((b-a)) >&2"


def client(cmd: str, timeout: int = 120) -> tuple[str, int]:
    if DRY:
        print("+ client:", cmd)
        return "", 0
    r = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            *CLI,
            "bench-client",
            "sh",
            "-c",
            CLIENT_CPU.format(cmd=cmd),
        ],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    cpu = int(r.stderr.strip().split("CLIENTCPU")[-1])
    return r.stdout, cpu


def parse_wrk(out: str) -> dict:
    res = {"errors": 0, "non2xx": 0}
    for line in out.splitlines():
        s = line.split()
        if line.startswith("Requests/sec:"):
            res["rps"] = float(s[1])
        elif "requests in" in line:
            res["requests"] = int(s[0])
        elif line.strip().startswith("Socket errors"):
            res["errors"] = sum(
                int(x.strip(",")) for x in s[1:] if x.strip(",").isdigit()
            )
        elif line.strip().startswith("Non-2xx"):
            res["non2xx"] = int(s[-1])
    return res


def wrk(ep: str, secs: int) -> dict:
    c0 = cg_cpu()
    out, ccpu = client(f"wrk -t4 -c256 -d{secs}s {URL}{ep}")
    srv = cg_cpu() - c0
    res = parse_wrk(out) if out else {"rps": 0, "requests": 0}
    res.update(
        srv_cpu_usec=srv,
        client_cpu_usec=ccpu,
        secs=secs,
        client_cpu_share=ccpu / (secs * 4e6),
        srv_cpu_share=srv / (secs * 2e6),
    )
    return res


def oha(ep: str, rate: int, secs: int) -> dict:
    c0 = cg_cpu()
    out, ccpu = client(
        f"oha -z {secs}s -c 256 -q {rate} --latency-correction --no-tui --output-format json {URL}{ep}"
    )
    srv = cg_cpu() - c0
    if DRY:
        return {"rate": rate, "ok": True, "rps": rate, "p99": 0.001}
    d = json.loads(out)
    codes = d.get("statusCodeDistribution", {})
    ok200 = codes.get("200", 0)
    total = sum(codes.values()) + sum(
        v for k, v in d.get("errorDistribution", {}).items() if "deadline" not in k
    )
    rps = ok200 / secs
    p = d["latencyPercentiles"]
    res = {
        "rate": rate,
        "rps": rps,
        "p50": p["p50"],
        "p99": p["p99"],
        "p999": p["p99.9"],
        "success": ok200 / total if total else 0,
        "errors": d.get("errorDistribution", {}),
        "srv_cpu_usec": srv,
        "client_cpu_usec": ccpu,
        "cpu_usec_per_req": srv / ok200 if ok200 else None,
        "client_cpu_share": ccpu / (secs * 4e6),
        "srv_cpu_share": srv / (secs * 2e6),
        "secs": secs,
    }
    res["ok"] = res["p99"] <= SLO_P99 and rps >= 0.98 * rate and res["success"] >= 0.999
    return res


def power() -> str:
    """'AC Power' or 'Battery Power' (macOS pmset); 'unknown' elsewhere."""
    try:
        out = subprocess.run(
            ["pmset", "-g", "batt"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        ).stdout
    except FileNotFoundError:
        return "unknown"
    return out.split("'")[1] if "'" in out else "unknown"


def run_lang(lang: str, run: int, emit) -> None:
    if (p := power()) == "Battery Power" and not DRY:
        raise SystemExit(
            "on battery: the CPU is throttled, numbers would not count. Plug in and run again."
        )
    start(lang)
    others = [
        n
        for n in sh(["docker", "ps", "--format", "{{.Names}}"]).split()
        if n != "bench-srv"
    ]
    emit(
        {
            "run": run,
            "lang": lang,
            "phase": "idle",
            "power": p,
            "other_containers": others,
            **proc_status(),
        }
    )
    wrk("json", 5)  # warm-up
    maxes = {}
    for ep in ENDPOINTS:
        r = wrk(ep, 15)
        maxes[ep] = r.get("rps", 0)
        emit({"run": run, "lang": lang, "phase": "max", "ep": ep, **r})
    for ep in ENDPOINTS:
        r = oha(ep, EFF_RATE[ep], 15)
        emit({"run": run, "lang": lang, "phase": "eff", "ep": ep, **r})
    for ep in ENDPOINTS:
        top = maxes[ep] or 100000
        step = max(1000, round(top * 0.1 / 1000) * 1000)
        rate = max(step, round(top * 0.5 / 1000) * 1000)
        best = 0
        for _ in range(14):
            r = oha(ep, rate, 8)
            emit({"run": run, "lang": lang, "phase": "ladder", "ep": ep, **r})
            if not r["ok"]:
                break
            best = rate
            rate += step
        emit(
            {
                "run": run,
                "lang": lang,
                "phase": "slo",
                "ep": ep,
                "best_rate": best,
                "failed_at": rate,
            }
        )
    emit({"run": run, "lang": lang, "phase": "after", **proc_status()})
    sh(["docker", "rm", "-f", "bench-srv"])


def main() -> int:
    global DRY
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--out", default=str(Path(__file__).parent / "raw/results.jsonl"))
    ap.add_argument("--langs", default=",".join(LANGS))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    DRY = a.dry_run
    langs = a.langs.split(",")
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

    try:
        for run in range(1, a.runs + 1):
            k = (run - 1) % len(langs)
            for lang in langs[k:] + langs[:k]:
                run_lang(lang, run, emit)
    finally:
        sh(["docker", "rm", "-f", "bench-srv"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
