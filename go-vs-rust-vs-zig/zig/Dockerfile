FROM debian:trixie-slim AS zig
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl xz-utils && rm -rf /var/lib/apt/lists/*
ARG ZIG=0.17.1
ARG TARGETARCH
# sha256 from ziglang.org/download/index.json
RUN case "${TARGETARCH:-arm64}" in \
      arm64) A=aarch64; SHA=a1546d5646eb184437918d6635ca6b762a0e889eac09cef720ee7a1ed3fe7795 ;; \
      amd64) A=x86_64; SHA=3581863e3cbcfd0fce0efc682ce7e9e93da96668a977791d356a26d2a7e9b17a ;; \
      *) echo "unsupported arch ${TARGETARCH}"; exit 1 ;; esac \
 && curl -fsSL -o /tmp/zig.tar.xz https://ziglang.org/download/${ZIG}/zig-${A}-linux-${ZIG}.tar.xz \
 && echo "${SHA}  /tmp/zig.tar.xz" | sha256sum -c - \
 && mkdir /opt/zig && tar -xJf /tmp/zig.tar.xz -C /opt/zig --strip-components=1 && rm /tmp/zig.tar.xz
ENV PATH=/opt/zig:$PATH

FROM zig AS build
WORKDIR /src
COPY build.zig build.zig.zon ./
COPY src ./src
RUN zig build -Doptimize=ReleaseFast && cp zig-out/bin/server /server

FROM debian:trixie-slim
COPY --from=build /server /server
EXPOSE 8080
ENTRYPOINT ["/server"]
