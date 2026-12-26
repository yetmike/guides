# Discarded: plain node, one cluster per run (06:46 to 06:58 CET)

Every image was really gone before its start (`cold: true`) and the kubelet's pull times are steady, but the time from
"pulled" to the first HTTP 200 jumped from the usual 0.45 s to 1 to 24 s in 9 of 40 starts, for every image size. That
came with a cleanup step that removed the old pod's sandbox with crictl behind the kubelet's back. The step is gone:
every start now gets a fresh cluster (`--per-start`), so there is nothing to clean. Kubelet pull medians from this
run, for reference (s, LAN / 200 Mbit/s): distroless 0.12 / 0.18, Alpine 0.08 / 0.33, Ubuntu 0.33 / 1.60, Ubuntu + 500 MB 1.04 / 23.93.
