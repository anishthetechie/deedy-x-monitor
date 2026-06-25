# Deedy Watcher — minimal image to run a single monitoring cycle.
FROM python:3.12-slim

# No .pyc, unbuffered logs (so audit/console output streams in containers/CI).
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    # Persist SQLite outside the image layer (mount a volume at /data).
    DATABASE_URL=sqlite:////data/deedy_monitor.sqlite3

WORKDIR /app

# Install dependencies first for better layer caching.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy the application code and config.
COPY deedy_monitor ./deedy_monitor
COPY config ./config
COPY pyproject.toml README.md ./

# State lives here; declare it as a volume so it survives container restarts.
RUN mkdir -p /data
VOLUME ["/data"]

# Run as a non-root user.
RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app /data
USER appuser

# `python -m deedy_monitor <args>`; default is a single live check.
ENTRYPOINT ["python", "-m", "deedy_monitor"]
CMD ["check", "--once"]
