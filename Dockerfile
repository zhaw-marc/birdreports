# Abdeckungs-Explorer: marimo-App als Container (lokal mit Docker Compose, spaeter Cloud Run).
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    BIRDREPORTS_DATA=/data \
    PORT=8080

WORKDIR /srv

COPY app/requirements.txt /srv/requirements.txt
RUN pip install -r /srv/requirements.txt

# Nur die App und die Serving-Tabellen. platform_clean.parquet (gehashte Beobachter)
# und die DuckDB bleiben draussen: Im Betrieb liegen nur aggregierte Zahlen.
COPY app/coverage_data.py app/coverage_explorer.py app/coverage_explorer.css /srv/app/
# Welche Dateien aus build_out/ ins Image kommen, regelt .dockerignore (Live-Ebene optional).
COPY build_out/ /data/

RUN useradd --create-home --uid 1000 app && chown -R app /srv
USER app

EXPOSE 8080
# Cloud Run setzt PORT; lokal gilt der Standard 8080.
CMD ["sh", "-c", "exec marimo run app/coverage_explorer.py --host 0.0.0.0 --port ${PORT} --headless"]