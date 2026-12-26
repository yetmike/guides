# Test pod image for the CNI benchmark: iperf3 (throughput) + fortio (HTTP latency) + curl (policy checks).
FROM fortio/fortio:1.77.0 AS fortio
FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends iperf3=3.18-2+deb13u2 curl=8.14.1-2+deb13u7 ca-certificates \
 && rm -rf /var/lib/apt/lists/*
COPY --from=fortio /usr/bin/fortio /usr/bin/fortio
