# Discarded: stargz node, one cluster per run (06:58 to 07:05 CET)

Three images started one after another on the same node. The eStargz images are lazy: after their pod is gone, the
snapshotter keeps fetching the rest of the 556 MB layer in the background, on the same 200 Mbit/s link as the next
pull. Starts that followed an eStargz image were slow (plain eStargz 22 to 48 s, the normal image once 48 s instead of
24 s), starts that came first in a fresh cluster were not. Likely cause, not proven: the background fetch (the
snapshotter's logs went with the cluster). The stargz node was measured again with `--per-start` (a fresh cluster for
every start). The plain node rows of this run are kept in `../results.jsonl` (normal pulls have no background work).
