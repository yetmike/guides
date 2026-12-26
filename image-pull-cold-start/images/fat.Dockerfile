FROM golang:1.27.5-alpine@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa AS build
WORKDIR /src
COPY app/ .
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /app .
FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09
# 500 MB the app never reads (stands in for the SDKs, models and tools big images carry); random, so it does not compress
RUN head -c 524288000 /dev/urandom > /opt/unused.bin
COPY --from=build /app /app
ENTRYPOINT ["/app"]
