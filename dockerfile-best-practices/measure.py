#!/usr/bin/env python3
"""Build every step in steps/ and print the scoreboard from the video.

For each step it measures:
  context   size of the build context Docker received
  size      image size (docker images)
  cold      build time with --no-cache (layer cache off; cache mounts and pulled base images stay)
  code      rebuild time after a one-line change in main.py
  dep       rebuild time after a dependency change (a new package in uv.lock)
  token     is the fake token readable in `docker history`?
  .env      is the .env file inside the image?
  stop      seconds `docker stop` takes
  uid       the user the app runs as

Needs: Docker Engine 23+ (BuildKit), Python 3.10+. No packages to install.
The token is fake and is passed only to this local build.

  ./measure.py                 all steps
  ./measure.py 00-naive final  some steps
  ./measure.py --dry-run       print what would run
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STEPS = HERE / "steps"
# the production extras are measured by hand (README "Five more for production"): no shell for `id`, a different app
EXTRA = {"07-hardened-base", "08-go-scratch"}
FAKE_TOKEN = "ghp_FAKE_demo_token_not_real"
TIMEOUT = 900


def run(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    env: dict | None = None,
    check: bool = True,
) -> str:
    p = subprocess.run(
        cmd,
        check=False,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
    )
    if check and p.returncode != 0:
        sys.exit(f"failed: {' '.join(cmd)}\n{p.stdout}\n{p.stderr}")
    return p.stdout + p.stderr


def build(ctx: Path, tag: str, *, no_cache: bool = False) -> tuple[float, str]:
    """Build ctx as tag, return (seconds, plain build log). Base images stay cached."""
    env = dict(os.environ, GITHUB_TOKEN=FAKE_TOKEN, BUILDKIT_PROGRESS="plain")
    cmd = ["docker", "build", "-t", tag, "--build-arg", f"GITHUB_TOKEN={FAKE_TOKEN}"]
    if no_cache:
        cmd.append("--no-cache")
    if "--mount=type=secret" in (ctx / "Dockerfile").read_text():
        cmd += ["--secret", "id=github_token,env=GITHUB_TOKEN"]
    t = time.monotonic()
    log = run(cmd + ["."], cwd=ctx, env=env)
    return time.monotonic() - t, log


def context_size(log: str) -> str:
    sizes = re.findall(r"transferring context: ([\d.]+[kMG]?B)", log)
    return sizes[-1] if sizes else "?"


def stop_seconds(tag: str) -> float:
    name = f"measure-{os.getpid()}"
    run(["docker", "run", "-d", "--name", name, tag])
    time.sleep(3)
    t = time.monotonic()
    run(["docker", "stop", name])
    took = time.monotonic() - t
    run(["docker", "rm", name])
    return took


def fake_repo_junk(ctx: Path) -> None:
    """What a real checkout has next to the Dockerfile: a .git folder and a .env file."""
    (ctx / ".env").write_text("DB_PASSWORD=not-a-real-password\n")
    git = ctx / ".git"
    git.mkdir()
    (git / "pack-demo.bin").write_bytes(os.urandom(50 * 1024 * 1024))


def measure(step: Path) -> dict[str, str]:
    tag = f"dbp:{step.name}"
    with tempfile.TemporaryDirectory(prefix="dbp-") as tmp:
        ctx = Path(tmp) / step.name
        shutil.copytree(step, ctx)
        fake_repo_junk(ctx)
        cold, log = build(ctx, tag, no_cache=True)
        main = ctx / "main.py"
        main.write_text(main.read_text() + "\n# a one-line change\n")
        code, _ = build(ctx, tag)
        # a dependency change: add one small package to the lockfile
        run(["uv", "add", "--no-sync", "-q", "--project", str(ctx), "humanize"])
        dep, _ = build(ctx, tag)
        history = run(["docker", "history", "--no-trunc", tag])
        env_inside = run(
            [
                "docker",
                "run",
                "--rm",
                tag,
                "sh",
                "-c",
                "test -f /app/.env && echo yes || echo no",
            ]
        ).strip()
        uid = run(["docker", "run", "--rm", tag, "id", "-u"]).strip()
        size = run(["docker", "images", tag, "--format", "{{.Size}}"]).strip()
        stop = stop_seconds(tag)
    return {
        "step": step.name,
        "context": context_size(log),
        "size": size,
        "cold": f"{cold:.1f}s",
        "code": f"{code:.1f}s",
        "dep": f"{dep:.1f}s",
        "token": "LEAKED" if FAKE_TOKEN in history else "clean",
        ".env": "inside" if env_inside == "yes" else "no",
        "stop": f"{stop:.1f}s",
        "uid": uid,
    }


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "steps", nargs="*", help="step folders (default: all but 07 and 08)"
    )
    ap.add_argument("--dry-run", action="store_true", help="list the steps and exit")
    args = ap.parse_args()
    steps = (
        [STEPS / s for s in args.steps]
        if args.steps
        else sorted(
            p
            for p in STEPS.iterdir()
            if (p / "Dockerfile").exists() and p.name not in EXTRA
        )
    )
    for s in steps:
        if not (s / "Dockerfile").exists():
            sys.exit(f"no Dockerfile in {s}")
    if args.dry_run:
        print("would build:", *[s.name for s in steps], sep="\n  ")
        return
    if not shutil.which("docker") or not shutil.which("uv"):
        sys.exit("needs docker and uv in PATH")
    rows = []
    for s in steps:
        print(f"building {s.name} ...", file=sys.stderr, flush=True)
        rows.append(measure(s))
    cols = list(rows[0])
    width = {c: max(len(c), *(len(r[c]) for r in rows)) for c in cols}
    print("  ".join(c.ljust(width[c]) for c in cols))
    for r in rows:
        print("  ".join(r[c].ljust(width[c]) for c in cols))


if __name__ == "__main__":
    main()
