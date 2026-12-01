FROM ghcr.io/astral-sh/uv:0.13.10-python3.13-trixie-slim AS builder
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_DEV=1 UV_PYTHON_DOWNLOADS=0
WORKDIR /app
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --frozen --no-install-project --no-editable
COPY pyproject.toml uv.lock LICENSE ./
COPY needledrop ./needledrop
# uv reuses the project's built wheel until pyproject.toml changes, and the cache mount outlives builds, so without
# --reinstall-package a local build after a source-only change would install the old code. CI starts with no cache.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-editable --reinstall-package needledrop

FROM python:3.13-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends \
    alsa-utils && rm -rf /var/lib/apt/lists/*
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"
ENTRYPOINT ["needledrop"]
CMD ["--config", "/etc/needledrop/config.yaml"]
