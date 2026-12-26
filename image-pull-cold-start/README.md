# Image pull cold start: distroless vs Alpine vs Ubuntu vs lazy pull

The benchmark from the video. One Go web server is packed into four images: distroless, Alpine, Ubuntu, and Ubuntu
plus 500 MB of files the app never reads. Each start gets a fresh kind node, and the timer runs from
`kubectl apply` to the first HTTP 200. The registry is tested unshaped and held to 200 Mbit/s. The big image is also
converted to eStargz and started with lazy pulling on the stargz-snapshotter kind node.

| File | What |
|---|---|
| `mise.toml` | kind 0.33.0, kubectl 1.38.0, helm 4.3.3, pinned for this folder only |
| `app/` | the Go app (answers `ok` on `/`) |
| `images/` | one Dockerfile per image, every base pinned by digest; `tc.Dockerfile` is the traffic shaper sidecar |
| `coldstart.py` | the driver (Python 3.9+, standard library only): registry, images, clusters, eStargz conversion, starts, JSON lines |
| `summarize.py` | medians -> a Markdown table and `raw/summary.json` (`--brief` for a short table) |
| `RESULTS.md`, `raw/` | the numbers from the video, plus three discarded runs and why they were dropped |

## Needs

- Docker with at least 4 CPUs (the node is pinned to cores 0-3) and 8 GB of memory, on arm64 or amd64.
- [mise](https://mise.jdx.dev) for the pinned tools: run `mise trust && mise install` in this folder. `coldstart.py`
  calls kind and kubectl through `mise x --`, so mise is required.
- Python 3.9 or newer, and internet access for the base images and the two kind node images.
- About 15 GB of free Docker disk space, and about an hour for the full run (70 starts, a new cluster for each).
- On a laptop, plug it in: `coldstart.py` refuses to start on battery on macOS.

## Run

```bash
mise trust && mise install
python3 coldstart.py --dry-run --per-start --runs 1     # print every command, change nothing
python3 coldstart.py --quick --out raw/quick.jsonl      # smoke test: 1 run, unshaped, numbers do not count
python3 coldstart.py --per-start --runs 5 --out raw/mine.jsonl
python3 summarize.py raw/mine.jsonl --brief
python3 summarize.py --brief                            # the numbers from the video, from raw/results.jsonl
```

Always pass `--out`: without it `coldstart.py` appends to `raw/results.jsonl`, the file with the video's runs, and
your runs get mixed into its medians.

The script builds the four images and pushes them to a local `registry:3`, which is reachable as `reg:5000` on the
kind network and as `127.0.0.1:5001` from your machine. Then it creates the clusters `csplain` and `csstargz`,
starts each image 5 times per link speed, and deletes the clusters and the registry at the end (`--keep` keeps
them). On the first stargz cluster it converts the big image with `ctr-remote` (plain `convert --estargz`, and
`image optimize`) and pushes both versions.

If a run stops with an error, clean up by hand:

```bash
mise x -- kind delete cluster --name csplain
mise x -- kind delete cluster --name csstargz
docker rm -f pullreg pullreg-tc
```

The built images stay in your local Docker as `localhost:5001/cs:*` (about 600 MB); remove them with
`docker rmi $(docker images -q 'localhost:5001/cs')` when you are done.

## Expected output

```
cold start, median s        size MB      LAN  200mbit
distroless                        3     0.56     0.64
Alpine                            6     0.53     0.78
Ubuntu                           31     0.79     2.06
Ubuntu + 500 MB                 556     1.50    24.42
Ubuntu + 500 MB *               556     1.51    24.43
eStargz, plain convert *        558     0.52     0.58
eStargz, optimized *            558     0.50     0.58
* on the stargz-snapshotter node
```

Your absolute numbers will differ. The ratios should hold: on a fast link every image starts in about a second,
at 200 Mbit/s the start time follows the image size, and the lazy image starts about as fast as a tiny one.

## Caveats

- The video's numbers come from one VM on a laptop, where the unshaped link is memory. Trust the ratios, not the
  absolute seconds.
- 200 Mbit/s is the registry's egress held down with `tc tbf`, not a real network: no packet loss and no distance.
- The app reads only its own binary at start, which is the best case for lazy pulling.
- Use `--per-start`. The stargz snapshotter keeps fetching the rest of a lazy image in the background, and with
  several starts on one node, that background fetch shared the link with the next pull (`raw/discarded-shared-link/`).
- SOCI and Nydus are not tested. Each needs its own snapshotter set up inside the kind node.
