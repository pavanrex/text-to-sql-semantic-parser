FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TEXT_TO_SQL_DB_PATH=/app/data/demo.db
WORKDIR /app

COPY requirements.txt ./
RUN python -m pip install --only-binary=:all: -r requirements.txt \
    && python -m pip check \
    && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin studio

COPY app/ ./app/
COPY data/__init__.py data/schema.sql data/seed.py data/setup_db.py ./data/
# Generate and validate the synthetic database once. The runtime cannot replace it.
RUN python -c "import sqlite3; assert sqlite3.sqlite_version_info >= (3, 37, 0)" \
    && python -m data.setup_db \
    && chmod 0444 data/demo.db

USER studio
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=4s --start-period=5s --retries=3 \
    CMD ["python", "-c", "import json, urllib.request; assert json.load(urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)) == {'status': 'ok'}"]

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "210"]
