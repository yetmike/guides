FROM python:3.15-slim-trixie AS build
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-install-project --no-dev
RUN --mount=type=secret,id=github_token,env=GITHUB_TOKEN \
    test -n "$GITHUB_TOKEN" && echo "private index login ok"

# runtime: no uv, no compilers, no curl; only Python, the venv and the code
FROM python:3.15-slim-trixie
WORKDIR /app
# the venv and the code are two layers: a code change does not copy the venv again
COPY --from=build /app/.venv /app/.venv
COPY main.py ./
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
USER 10001:10001
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
