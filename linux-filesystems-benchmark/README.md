# ext4 vs XFS vs btrfs vs ZFS: the same disk, five filesystems

The benchmark from the video: one 8 GB disk image, formatted again for every filesystem with `mkfs` defaults,
the same fio jobs and a small-file test on each, 3 runs, medians.

| File | What |
|---|---|
| `Dockerfile` | Ubuntu 24.04 with fio 3.36, xfsprogs, btrfs-progs, e2fsprogs, zfsutils-linux 2.2.2 (versions pinned) |
| `fsbench.py` | runs inside the container: loop device, mkfs/zpool, fio jobs, small-file test, JSON lines on stdout |
| `run.sh` | builds the image and runs it privileged; your results go to `raw/mine.jsonl` (set `OUT=` to change) |
| `summarize.py` | medians -> a Markdown table and `raw/summary.json` (`--brief` for a short table) |
| `RESULTS.md`, `raw/` | the numbers from the video |

## Needs

- Linux with Docker (or a Docker VM such as Colima) whose kernel has the `xfs`, `btrfs` and `zfs` modules.
  Ubuntu kernels ship `zfs.ko` (the video used Colima's default Ubuntu VM, kernel 6.8, OpenZFS 2.2.2); the container
  loads the modules from the host's `/lib/modules`. If your kernel has no `zfs.ko`, leave ZFS out:
  `./run.sh --fs ext4,xfs,btrfs`. The userland in the image (`zfsutils-linux 2.2.2`) should match the kernel module's
  version.
- 4 CPUs for Docker (the container is pinned to cores 0-3).
- About 10 GB free under `/var/tmp` (the backing file is 8 GB) and about 30 minutes for 3 runs (the video's run took 30).
- The container runs `--privileged`: it creates a loop device, formats it and loads kernel modules.
  Run it on a test machine or VM, not on a server you care about.

## Run

```bash
./run.sh --dry-run               # builds the image, prints every command fsbench.py would run, changes nothing
./run.sh --quick --runs 1        # smoke test, about 2 minutes: 3 s jobs, small file (numbers do not count)
rm raw/mine.jsonl                # drop the smoke test before the real run
./run.sh --runs 3                # the real run, about 30 minutes: raw/mine.jsonl
python3 summarize.py raw/mine.jsonl --brief   # your medians (full table without --brief)
python3 summarize.py --brief     # the numbers from the video, from raw/results.jsonl
```

The Dockerfile pins exact Ubuntu package versions. Ubuntu removes old point releases from its mirrors, so if
`apt-get` cannot find one, drop the `=version` part and note the versions you got.

`run.sh` deletes the backing file and unloads `zfs` at the end. On a laptop, plug it in: `run.sh` refuses to start
on battery on macOS.

## What each test means

- Random read and write: 4 KB blocks, 32 in flight (`libaio`), direct I/O, 20 s after a 3 s ramp, 2 GB file.
- Sequential read and write: 1 MB blocks, 8 in flight.
- Write + fsync: one 4 KB write, then `fsync`, one at a time (what a database commit does).
- Small files: create 20,000 files of 4 KB (+ sync), stat them with a cold cache, delete them (+ sync). The
  "whole cycle" number is 60,000 operations over their total time.
- A fresh file for every job and the page cache dropped before it.
- ZFS: `ashift=12`, `primarycache=metadata` (ZFS 2.2 has no real O_DIRECT, so without this its reads come from RAM),
  ARC capped at 512 MB. `zfs16k` adds `recordsize=16K`, the usual database tuning.

## Results from the video

Medians of 3 runs (full table with every run in `RESULTS.md`).

| Test | ext4 | XFS | btrfs | ZFS | ZFS 16K |
|---|---|---|---|---|---|
| Random read 4K (IOPS) | 275k | 274k | 220k | 15k | 19k |
| Random write 4K (IOPS) | 62k | 105k | 45k | 11k | 17k |
| Sequential read (GB/s) | 17.1 | 17.1 | 17.5 | 11.3 | 3.9 |
| Sequential write (GB/s) | 4.8 | 5.1 | 2.1 | 2.1 | 1.4 |
| Write + fsync (IOPS) | 3,856 | 4,894 | 2,516 | 3,952 | 5,057 |
| Small files (operations/s) | 108k | 69k | 91k | 103k | 100k |

## Caveats

- Measured in a Linux VM on an Apple laptop: the VM's disk is a file on the Mac's SSD and macOS caches it, so
  sequential reads run at memory speed (17 GB/s), not SSD speed. Trust the ranking more than the absolute numbers.
- ZFS read numbers are worst case on purpose. ZFS 2.2 has no real O_DIRECT (it reads through its ARC; Direct I/O came
  in OpenZFS 2.3), so the pool uses `primarycache=metadata`: the ARC holds only metadata and data reads go to the disk,
  like the other filesystems with O_DIRECT. Real ZFS serves hot data from RAM and reads it much faster than shown here.
- One loop device on one file, `mkfs` defaults, no tuning except ZFS 16K. Your disk and your tuning will differ.
- XFS small-file numbers vary a lot between runs (create 27.7k to 49.6k files/s); its median is still last.
