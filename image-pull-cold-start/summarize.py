#!/usr/bin/env python3
"""Medians of coldstart.py runs: summarize.py [raw/results.jsonl] [--brief] -> table on stdout, raw/summary.json.

Per cluster, rate and image: median time from `kubectl apply` to the first HTTP 200 (ready_s) and the kubelet's
own pull time (pull_s), over the runs. Image sizes come from the registry (compressed layers + config).
"""

import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORDER = [("plain", "distroless"), ("plain", "alpine"), ("plain", "ubuntu"), ("plain", "fat"),
         ("stargz", "fat"), ("stargz", "fat-esgz"), ("stargz", "fat-esgz-opt")]
LABEL = {"distroless": "distroless", "alpine": "Alpine", "ubuntu": "Ubuntu", "fat": "Ubuntu + 500 MB",
         "fat-esgz": "eStargz, plain convert", "fat-esgz-opt": "eStargz, optimized"}


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    src = Path(args[0]) if args else HERE / "raw/results.jsonl"
    recs = [json.loads(x) for x in src.read_text().splitlines() if x.startswith("{")]
    by = defaultdict(list)
    sizes: dict = {}
    for r in recs:
        if r["phase"] == "start":
            by[(r["cluster"], r["rate"], r["image"])].append(r)
        elif r["phase"] == "images":
            sizes[r["cluster"]] = r["sizes"]
    rates = sorted({k[1] for k in by}, key=lambda x: (x != "none", x))
    s: dict = {"rates": rates, "rows": {}}
    for cl, img in ORDER:
        for rate in rates:
            rs = by.get((cl, rate, img), [])
            if not rs:
                continue
            ready = [r["ready_s"] for r in rs if r.get("ready_s") is not None]
            pull = [r["pull_s"] for r in rs if r.get("pull_s") is not None]
            s["rows"][f"{cl}/{rate}/{img}"] = {
                "cluster": cl, "rate": rate, "image": img, "size": sizes.get(cl, {}).get(img),
                "ready_median": st.median(ready) if ready else None, "ready_runs": [round(x, 2) for x in ready],
                "pull_median": st.median(pull) if pull else None, "pull_runs": [round(x, 2) for x in pull],
            }
    dst = HERE / "raw/summary.json" if src.name == "results.jsonl" else src.with_name(src.stem + "-summary.json")
    dst.write_text(json.dumps(s, indent=1))
    rows = s["rows"]
    if "--brief" in sys.argv:  # medians only (fits a terminal on screen)
        print(f"{'cold start, median s':26s}{'size MB':>9s}" + "".join(f"{('LAN' if r == 'none' else r):>9s}" for r in rates))
        for cl, img in ORDER:
            ks = [f"{cl}/{r}/{img}" for r in rates]
            if not any(k in rows for k in ks):
                continue
            sz = rows[ks[0]]["size"] if ks[0] in rows else None
            name = LABEL[img] + (" *" if cl == "stargz" else "")
            print(f"{name:26s}{(f'{sz / 1e6:.0f}' if sz else '-'):>9s}" + "".join(
                f"{rows[k]['ready_median']:>9.2f}" if k in rows and rows[k]["ready_median"] is not None else f"{'-':>9s}" for k in ks))
        print("* on the stargz-snapshotter node")
        return 0
    out = [f"Medians of {max((len(v['ready_runs']) for v in rows.values()), default=0)} runs (runs in brackets). "
           "ready = kubectl apply to first HTTP 200; pull = kubelet 'Successfully pulled' time.", "",
           "| Image | Node | Size (MB) | " + " | ".join(f"ready, {r} (s) | pull, {r} (s)" for r in rates) + " |",
           "|---|---|---|" + "---|---|" * len(rates)]
    for cl, img in ORDER:
        ks = [f"{cl}/{r}/{img}" for r in rates]
        if not any(k in rows for k in ks):
            continue
        sz = next((rows[k]["size"] for k in ks if k in rows), None)
        cells = []
        for k in ks:
            v = rows.get(k)
            if not v:
                cells += ["-", "-"]
                continue
            cells.append(f"{v['ready_median']:.2f} ({', '.join(f'{x:.2f}' for x in v['ready_runs'])})" if v["ready_median"] is not None else "-")
            cells.append(f"{v['pull_median']:.2f}" if v["pull_median"] is not None else "-")
        out.append(f"| {LABEL[img]} | {cl} | {sz / 1e6:.0f} | " if sz else f"| {LABEL[img]} | {cl} | - | ")
        out[-1] += " | ".join(cells) + " |"
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
