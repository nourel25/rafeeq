FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.5 /uv /bin/uv

WORKDIR /app

# Install libraries first so code changes don't reinstall them on every build.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project

COPY src ./src
RUN uv sync --locked --no-dev --no-editable

RUN useradd --create-home rafeeq
USER rafeeq

EXPOSE 8000
CMD [".venv/bin/uvicorn", "rafeeq.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
