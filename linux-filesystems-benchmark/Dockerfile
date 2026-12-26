# fio + the four filesystems' tools. zfsutils 2.2.2 matches the Colima kernel's zfs.ko (2.2.2-0ubuntu9.4).
FROM ubuntu:24.04
RUN apt-get update && apt-get install -y --no-install-recommends \
    fio=3.36-1ubuntu0.1 xfsprogs=6.6.0-1ubuntu2.1 btrfs-progs=6.6.3-1.1build2 \
    e2fsprogs=1.47.0-2.4~exp1ubuntu4.1 zfsutils-linux=2.2.2-0ubuntu9.5 kmod python3 \
 && rm -rf /var/lib/apt/lists/*
COPY fsbench.py /fsbench.py
ENTRYPOINT ["python3", "/fsbench.py"]
