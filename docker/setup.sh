#!/bin/sh
# Runs before the API starts. Every step is safe to repeat.
set -e
alembic upgrade head
python -m data.seed --if-empty
python -m rafeeq.rag.ingest --if-missing
