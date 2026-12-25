# syntax=docker/dockerfile:1
# check=error=true

# same app as steps/final, on a distroless base: no shell, no package manager, runs as a non-root user (65532)
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv
# the -dev variant has a shell for the build stage; the runtime image does not
FROM cgr.dev/chainguard/python:latest-dev@sha256:d810424026be55b9c07a3fa366a0910c3c2d27a90e8c81b4cd1f64c80b8d037d AS build
COPY --from=uv /uv /usr/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PYTHON=/usr/bin/python
WORKDIR /app
RUN --mount=type=cache,target=/home/nonroot/.cache/uv,uid=65532 \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --locked --no-install-project --no-dev

FROM cgr.dev/chainguard/python:latest@sha256:e4f5806c31dcca9ad007ed4a938c2631db164e0e8947a20e086607ca772c668f
WORKDIR /app
COPY --link --from=build /app/.venv /app/.venv
COPY --link main.py ./
EXPOSE 8000
# the base image has ENTRYPOINT python; there is no shell, so exec form is the only form that works
ENTRYPOINT ["/app/.venv/bin/uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
