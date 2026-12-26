# ext4 vs XFS vs btrfs vs ZFS: results

Measured 2026-12-25 01:21 to 01:51 CET (VM clock in the raw lines is UTC), 3 runs, filesystem order rotated per run.
Power: AC the whole time (`run.sh` refuses to start on battery; `pmset -g log` shows no switch to battery after 00:38).
No other heavy job ran on the laptop at the same time.
Setup: Colima VM (aarch64, 8 vCPU, 16 GB), kernel 6.8.0-117-generic, fio 3.36, OpenZFS 2.2.2 (Ubuntu module),
container pinned to cores 0-3, one 8 GB backing file on a loop device with direct I/O, `mkfs` defaults.
ZFS: `ashift=12`, `primarycache=metadata` (no data in ARC, see Caveats), ARC capped at 512 MB. zfs16k = the same plus `recordsize=16K`.

Runs: 3 (medians; runs in brackets). Kernel 6.8.0-117-generic, fio-3.36, ZFS 2.2.2-0ubuntu9.4.

| Test | ext4 | xfs | btrfs | zfs | zfs16k |
|---|---|---|---|---|---|
| Random read 4K, QD32 (IOPS) | 275,123 (274,604, 275,951, 275,123) | 273,687 (273,659, 274,268, 273,687) | 220,352 (220,543, 220,352, 219,821) | 15,050 (15,339, 15,050, 14,866) | 19,363 (19,363, 18,422, 19,590) |
| Random write 4K, QD32 (IOPS) | 62,188 (64,812, 55,171, 62,188) | 105,313 (105,313, 105,269, 106,880) | 45,260 (45,218, 45,389, 45,260) | 11,034 (11,034, 10,957, 11,049) | 17,217 (17,162, 17,217, 17,470) |
| Sequential read 1M (MB/s) | 17,068 (17,533, 17,068, 16,961) | 17,079 (16,678, 17,413, 17,080) | 17,485 (17,664, 17,485, 17,248) | 11,278 (11,278, 11,344, 11,147) | 3,904 (3,720, 4,360, 3,904) |
| Sequential write 1M (MB/s) | 4,827 (4,806, 4,827, 4,874) | 5,053 (5,053, 5,022, 5,121) | 2,092 (2,092, 2,064, 2,190) | 2,107 (2,127, 2,085, 2,107) | 1,413 (1,405, 1,414, 1,413) |
| 4K write + fsync, one at a time (IOPS) | 3,856 (3,849, 3,875, 3,856) | 4,894 (4,894, 4,847, 4,907) | 2,516 (2,516, 2,486, 2,516) | 3,952 (3,952, 3,963, 3,822) | 5,057 (5,057, 5,083, 5,054) |
| fsync p99 (µs) | 317 (322, 317, 317) | 264 (261, 264, 264) | 489 (494, 490, 490) | 264 (264, 264, 293) | 264 (264, 259, 268) |
| Small files, whole cycle (operations/s) | 108,115 (108,072, 118,066, 108,115) | 69,471 (69,471, 75,669, 57,359) | 91,119 (93,610, 91,119, 89,370) | 102,985 (102,985, 103,907, 100,525) | 99,728 (101,499, 99,728, 93,674) |
| Create 20k small files (files/s) | 59,639 (59,639, 68,840, 59,506) | 49,345 (49,627, 49,345, 27,713) | 52,567 (55,321, 52,567, 51,561) | 69,248 (69,248, 69,857, 68,843) | 68,930 (69,296, 68,930, 56,643) |
| Stat them, cold cache (files/s) | 219,389 (220,140, 219,389, 218,420) | 150,331 (148,452, 150,331, 160,046) | 223,621 (222,623, 229,389, 223,621) | 210,976 (208,990, 210,976, 211,042) | 210,949 (210,949, 211,653, 207,064) |
| Delete them (files/s) | 157,113 (155,059, 158,101, 157,113) | 78,562 (61,362, 78,562, 100,304) | 104,806 (105,487, 104,806, 103,072) | 100,963 (100,963, 101,863, 94,524) | 96,287 (96,287, 92,168, 104,799) |

Spread over 20% (max-min / median): xfs meta.cycle_per_s 26%; xfs meta.create_per_s 44%; xfs meta.delete_per_s 50%

## Points (the video's scoreboard)

Rule: results within 5% of the best share the point.

| Test | Point | Why |
|---|---|---|
| Random read 4K | ext4, XFS | 275.1k vs 273.7k (0.5%) |
| Random write 4K | XFS | 105.3k, 1.7x ext4 |
| Sequential read 1M | ext4, XFS, btrfs | 17.1, 17.1, 17.5 GB/s (2.4%); host cache, see caveats |
| Sequential write 1M | XFS, ext4 | 5.05 vs 4.83 GB/s (4.5%) |
| 4K write + fsync | zfs16k, XFS | 5,057 vs 4,894 (3.2%) |
| Small files cycle | ext4, ZFS | 108.1k vs 103.0k (4.7%) |

Total: XFS 5, ext4 4, btrfs 1, ZFS 1, ZFS 16K 1.

## Caveats

- The VM's disk is a file on the Mac's SSD, and macOS caches it: sequential reads reach 17 GB/s, which is memory
  speed, not SSD speed. Rankings hold better than absolute numbers; sequential read is close to a test of the
  filesystem's code path only.
- ZFS normally keeps hot data in its ARC (RAM). `primarycache=metadata` turns that off so every read goes to the disk,
  like the others with O_DIRECT. Real ZFS reads of hot data are much faster than shown here.
- XFS small-file numbers vary a lot between runs (create 27.7k to 49.6k, delete 61k to 100k); its median is still last.
