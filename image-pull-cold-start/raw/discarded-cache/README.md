# Discarded: cached pulls (05:15 to 05:21 CET)

The first measured run used one cluster per node type for all runs. Some starts found the image still on the node
(kubelet pull time 14 to 40 ms for the 556 MB image): the force-deleted pod's exited containers still pinned their
image, so `crictl rmi` failed. On the stargz node, the snapshotter's own cache kept lazily fetched layers, so even the
plain eStargz conversion started in 0.5 s. None of these numbers are used. `coldstart.py` now makes a fresh cluster
for every run, removes the old pod sandbox before removing the image, and records `cold` (image really gone).
