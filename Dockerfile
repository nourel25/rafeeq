# One image for the API, the UI and the setup step. See docker-compose.yml.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.5 /uv /bin/uv

WORKDIR /app

# Install libraries first, so that only a new uv.lock installs them again. The cache
# keeps the downloads between builds and stays out of the image.
ENV UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --group ml --group ui --no-install-project

COPY README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --group ml --group ui --no-editable

COPY alembic.ini ./
COPY alembic ./alembic
COPY data ./data
COPY ui ./ui
COPY docker/setup.sh ./docker/

# The models are downloaded into a volume. It takes the owner of this folder.
RUN useradd --create-home rafeeq && install -d -o rafeeq /home/rafeeq/.cache/huggingface
USER rafeeq

ENV PATH="/app/.venv/bin:$PATH" PYTHONPATH=/app PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["uvicorn", "rafeeq.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
