"""A tiny API for the Dockerfile demo: one route and a health check."""

import os

from fastapi import FastAPI

app = FastAPI()


@app.get("/")
def hello() -> dict[str, str]:
    return {"hello": "from a container", "uid": str(os.getuid())}


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}
