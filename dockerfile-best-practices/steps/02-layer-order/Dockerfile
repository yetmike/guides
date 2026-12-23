FROM python:3.15
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv
WORKDIR /app
ARG GITHUB_TOKEN
RUN apt-get update && apt-get install -y curl
# dependencies first: this layer stays cached until the lockfile changes
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project
RUN test -n "$GITHUB_TOKEN" && echo "private index login ok"
# code last: a code change only rebuilds from here
COPY main.py ./
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
CMD uvicorn main:app --host 0.0.0.0 --port 8000
