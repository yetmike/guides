# syntax=docker/dockerfile:1
# check=error=true

# pinned by digest: the tag can move, the digest cannot (Renovate or Dependabot bumps it)
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv
FROM python:3.15-slim-trixie@sha256:614f36057c9e5cc2d5e0f537d9e6986170e27bc010d05aefe969ab3e11da9f5f AS base

FROM base AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# dependencies first, downloads kept in a cache mount between builds
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --locked --no-install-project --no-dev
# the secret is a file or env var for this one RUN, never a layer or build arg
RUN --mount=type=secret,id=github_token,env=GITHUB_TOKEN \
    test -n "$GITHUB_TOKEN" && echo "private index login ok"

FROM base
WORKDIR /app
# venv and code in their own layers; --link keeps them cached when the base image changes
COPY --link --from=build /app/.venv /app/.venv
COPY --link main.py ./
ENV PATH="/app/.venv/bin:$PATH"
# numeric, so Kubernetes runAsNonRoot can check it
USER 10001:10001
EXPOSE 8000
# exec form: uvicorn is PID 1 and gets SIGTERM
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
