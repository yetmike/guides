# Load generators: oha 1.17.0 (rate-limited runs, latency correction) and wrk 4.2.0 (max throughput).
FROM debian:trixie-slim AS wrk
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git build-essential unzip perl libssl-dev && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 1 --branch 4.2.0 https://github.com/wg/wrk /wrk && cd /wrk && test "$(git rev-parse HEAD)" = a211dd5a7050b1f9e8a9870b95513060e72ac4a0 && make -j4 WITH_OPENSSL=/usr

FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl libssl3 && rm -rf /var/lib/apt/lists/*
ARG OHA=v1.17.0
ARG TARGETARCH
# sha256 from the GitHub release assets
RUN case "${TARGETARCH:-arm64}" in \
      arm64) SHA=0b360c858f6277a5fca691d38adbd2dbc8c344d049ddf1a12fee8a762351ea24 ;; \
      amd64) SHA=85c6eb98066b8c8bd513b2dd96fafd8f9863249ea653606bae1ca2e3a75c43d2 ;; \
      *) echo "unsupported arch ${TARGETARCH}"; exit 1 ;; esac \
 && curl -fsSL -o /usr/local/bin/oha https://github.com/hatoo/oha/releases/download/${OHA}/oha-linux-${TARGETARCH:-arm64} \
 && echo "${SHA}  /usr/local/bin/oha" | sha256sum -c - && chmod +x /usr/local/bin/oha
COPY --from=wrk /wrk/wrk /usr/local/bin/wrk
