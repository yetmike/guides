# syntax=docker/dockerfile:1
# check=error=true

# the compiler runs on your machine's platform and cross-compiles for the target, so no emulation
FROM --platform=$BUILDPLATFORM golang:1.27-alpine@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa AS build
ARG TARGETOS TARGETARCH
WORKDIR /src
COPY go.mod main.go ./
RUN --mount=type=cache,target=/root/.cache/go-build \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /hello .

# scratch is empty: no shell, no libc, no package manager, only the binary
FROM scratch
COPY --from=build /hello /hello
USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["/hello"]
