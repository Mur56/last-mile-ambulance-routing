# syntax=docker/dockerfile:1.7
FROM python:3.11.8-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_LINK_MODE=copy \
    PATH=/workspace/.venv/bin:${PATH}

WORKDIR /workspace

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --create-home app \
    && pip install --no-cache-dir uv

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --extra speech --no-install-project

COPY alembic.ini ./
COPY backend ./backend
COPY config ./config
COPY data/synthetic ./data/synthetic

RUN mkdir -p /workspace/.runtime/audio-quarantine /workspace/.runtime/operational-audio \
    && chown -R app:app /workspace/.runtime

USER app
EXPOSE 8000

CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--ws-max-size", "8192"]
