# Dockerfile best practices

Companion files for the video **Give Me 11 Minutes and I'll Teach You Every Dockerfile Best Practice**.
One small FastAPI app, one bad Dockerfile, and the same Dockerfile fixed one step at a time. Every step is a folder you can build,
and `measure.py` prints the scoreboard from the video on your own machine.

| Folder / file | What it shows |
|---|---|
| [`app/`](app/) | the demo app: `main.py`, `pyproject.toml`, `uv.lock`, `requirements.txt` (FastAPI, uvicorn, pandas, SQLAlchemy, psycopg, boto3) |
| [`steps/00-naive`](steps/00-naive/Dockerfile) | the nine-line Dockerfile from the start of the video: token in a build arg, `COPY . .`, full Python image, shell-form `CMD` |
| [`steps/01-dockerignore`](steps/01-dockerignore/) | `.dockerignore`: the build context drops from 52 MB to 52 kB, `.env` stays out of the image |
| [`steps/02-layer-order`](steps/02-layer-order/Dockerfile) | lockfile first, install, code last: a code change no longer reinstalls the packages |
| [`steps/03-multi-stage`](steps/03-multi-stage/Dockerfile) | build stage with uv, runtime stage from `python:3.15-slim-trixie` with only the venv and the code |
| [`steps/04-cache-mount`](steps/04-cache-mount/Dockerfile) | `RUN --mount=type=cache`: adding `rich` downloads 4 packages (rich and its dependencies), not all 30 |
| [`steps/05-secret-mount`](steps/05-secret-mount/Dockerfile) | `RUN --mount=type=secret,env=...`: the token never reaches a layer, the history or a build arg |
| [`steps/06-exec-form-user`](steps/06-exec-form-user/Dockerfile) | JSON-form `CMD` (uvicorn is PID 1, `docker stop` takes 0.3 s, not 10 s) and `USER 10001` |
| [`steps/final`](steps/final/Dockerfile) | all of it, plus `# syntax=docker/dockerfile:1`, `# check=error=true`, base images pinned by digest, `COPY --link`, bind mounts for the lockfile |
| [`steps/quick`](steps/quick/) | the quick ones: a heredoc `RUN`, `COPY --exclude`, apt with and without recommended packages |
| [`steps/07-hardened-base`](steps/07-hardened-base/Dockerfile) | the final app on Chainguard's distroless Python image: no shell, no package manager, non-root (65532) |
| [`steps/08-go-scratch`](steps/08-go-scratch/) | a tiny Go version of the app, cross-compiled with `$BUILDPLATFORM`, on `scratch` |
| [`measure.py`](measure.py) | builds each step and prints the scoreboard (Python 3.10+, standard library only) |

## Needs

- Docker Engine 23+ or Docker Desktop (BuildKit is the default builder). Tested on Docker Engine 29.5 with Buildx 0.39, arm64.
- [uv](https://docs.astral.sh/uv/) (only for `measure.py`, which adds a dependency to test the cache mount).
- About 5 GB of disk for the images; the naive image alone is over 2 GB.

## Run it

```sh
git clone https://github.com/yetmike/guides && cd guides/dockerfile-best-practices
./measure.py                       # all steps, about 5 minutes
./measure.py 00-naive final        # just the two ends
./measure.py --dry-run             # list what it would build
```

`measure.py` copies each step to a temp folder and adds what a real checkout has next to a Dockerfile: a 50 MB `.git` folder and a `.env`
file with a fake password. The GitHub token it passes is fake too (`ghp_FAKE_demo...`). Nothing leaves your machine.

Results on my laptop (Apple M5 Max, Docker in a Colima VM, fast network). Your times will differ; the shape will not.

```
step               context  size    cold   code   dep    token   .env    stop   uid
00-naive           52.49MB  2.27GB  17.9s  17.4s  17.1s  LEAKED  inside  10.1s  0
01-dockerignore    52.95kB  2.16GB  17.1s  17.1s  17.2s  LEAKED  no      10.1s  0
02-layer-order     51.51kB  1.98GB  7.4s   0.5s   4.9s   LEAKED  no      10.1s  0
03-multi-stage     51.51kB  557MB   7.0s   0.5s   7.0s   clean   no      10.1s  0
04-cache-mount     51.51kB  557MB   7.2s   0.5s   6.1s   clean   no      10.1s  0
05-secret-mount    51.51kB  557MB   7.1s   0.5s   5.3s   clean   no      10.1s  0
06-exec-form-user  51.51kB  557MB   7.3s   1.1s   0.4s   clean   no      0.3s   10001
final              51.51kB  557MB   7.9s   0.6s   5.3s   clean   no      0.3s   10001
```

Columns: `context` = what the engine received before the build started, `code` = rebuild after a one-line change in `main.py`,
`dep` = rebuild after adding a package, `token` = is the fake token readable in `docker history`, `stop` = seconds `docker stop` takes.
`dep` is noisy on a fast network: the cache mount saves downloads, not much time here. Watch the log instead: adding `rich` with the mount says `Prepared 4 packages`, without it uv downloads all 30 again (pandas, numpy, botocore...). Steps that share the same build stage (05, 06) also reuse each other's layer cache, which is why 06 shows 0.4 s.
`cold` uses `--no-cache`: the layer cache is off, but cache mounts and pulled base images stay, so the first ever build is slower.

## The steps by hand

### 1. Let Docker find the bugs

```sh
docker build --check steps/00-naive
```

Expected (trimmed):

```
WARNING: SecretsUsedInArgOrEnv - Do not use ARG or ENV instructions for sensitive data (ARG "GITHUB_TOKEN")
WARNING: JSONArgsRecommended - JSON arguments recommended for CMD to prevent unintended behavior related to OS signals
```

`--check` builds nothing. Add `# check=error=true` as the second line of a Dockerfile (after the syntax line) and those warnings fail the build.
Rule list: https://docs.docker.com/reference/build-checks/

### 2. The token in the history

```sh
cd steps/00-naive
GITHUB_TOKEN=ghp_FAKE_demo_token_not_real docker build --build-arg GITHUB_TOKEN -t dbp:00-naive .
docker history --no-trunc dbp:00-naive | grep -o 'GITHUB_TOKEN=[^ ]*' | uniq
```

prints `GITHUB_TOKEN=ghp_FAKE_demo_token_not_real`. Anyone who can pull the image can read it. Docker's docs also warn that build
arguments can end up in provenance attestations. The fix (step 05):

```dockerfile
RUN --mount=type=secret,id=github_token,env=GITHUB_TOKEN \
    test -n "$GITHUB_TOKEN" && echo "private index login ok"
```

```sh
docker build --secret id=github_token,env=GITHUB_TOKEN -t dbp:05-secret-mount steps/05-secret-mount
docker history --no-trunc dbp:05-secret-mount | grep -c ghp_     # 0
```

The `test -n` line stands in for a real private-index login; it only proves the token is there during that one `RUN`.

### 3. PID 1 and the ten seconds

```sh
docker run -d --name web dbp:00-naive && sleep 3
docker exec web cat /proc/1/cmdline | tr '\0' ' '; echo     # /bin/sh -c uvicorn main:app ...
time docker stop web                                        # real 0m10.1s
```

In shell form `/bin/sh` is PID 1. It does not forward SIGTERM to uvicorn, so Docker waits 10 seconds and sends SIGKILL.
In Kubernetes the default grace period is 30 seconds. With the JSON form (`CMD ["uvicorn", ...]`) uvicorn is PID 1 and stops in about 0.3 s.
If you start your app from a shell script, end the script with `exec your-app`.

### 4. Cache mounts, the two catches

- On a fresh CI runner the cache mount is empty: `--cache-to` / `--cache-from` do not carry cache mounts.
- For apt, the official example first removes `/etc/apt/apt.conf.d/docker-clean` (the Debian and Ubuntu images delete downloaded packages after every install).
  Source: https://docs.docker.com/reference/dockerfile/#example-cache-apt-packages

### 5. Five more for production

Scan the images with [Trivy](https://trivy.dev) (free, runs in a container, the first run downloads its database):

```sh
alias trivy='docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v trivy-cache:/root/.cache aquasec/trivy:0.69.0'
vulns() { trivy image -q --format json "$1" | jq '[.Results[].Vulnerabilities[]?] | length'; }
vulns dbp:00-naive          # 3819 on the day I recorded
vulns dbp:final             # 217
docker build -t dbp:07-hardened-base steps/07-hardened-base
vulns dbp:07-hardened-base  # 0
docker run --rm --entrypoint sh dbp:07-hardened-base   # exec: "sh": executable file not found
```

The counts change every day: new CVEs get published and base images get patched. The gap between the images is what stays.
`cgr.dev/chainguard/python` is free without a login only as `latest` / `latest-dev`; the Dockerfile pins both by digest, so bump them like any other base.

One command, two platforms (needs the containerd image store, or a `docker-container` builder, and QEMU for the foreign one):

```sh
docker buildx build --platform linux/amd64,linux/arm64 -t dbp:multi steps/07-hardened-base
docker image ls --tree dbp:multi      # linux/amd64 and linux/arm64 under one tag
docker buildx build --platform linux/amd64,linux/arm64 -t dbp:go steps/08-go-scratch
docker image ls --tree dbp:go         # about 2.5 MB per platform
```

In `08-go-scratch` the compiler stage runs on `$BUILDPLATFORM` and cross-compiles for `$TARGETARCH`, so nothing runs under emulation.

apt and recommended packages (same base image, only `git`):

```sh
docker build -t dbp:apt-rec   -f steps/quick/Dockerfile.recommends    steps/quick
docker build -t dbp:apt-norec -f steps/quick/Dockerfile.no-recommends steps/quick
docker images 'dbp:apt*'      # 368MB vs 352MB (both clean the apt lists)
for t in apt-rec apt-norec; do docker run --rm dbp:$t sh -c 'dpkg -l | grep -c ^ii'; done   # 137 vs 119
```

## Caveats

- `python:3.15` and the uv image are pinned by digest only in `steps/final`. Digests change when the images are rebuilt; refresh them with
  `docker buildx imagetools inspect python:3.15-slim-trixie --format '{{.Manifest.Digest}}'`, or let Renovate or Dependabot do it.
- Alpine is skipped on purpose: it uses musl, and packages without a musl wheel compile from source.
- Docker Hardened Images (`dhi.io`) are free (Apache 2.0) but need `docker login dhi.io` with a Docker account, so they are not in the steps.
- `HEALTHCHECK` is not used: Kubernetes ignores it and uses readiness and liveness probes.

## Clean up

```sh
docker rm -f web web2 2>/dev/null; docker image rm $(docker images 'dbp' -q); docker volume rm trivy-cache
```
