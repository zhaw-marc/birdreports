#!/usr/bin/env bash
# Deployment der App auf Google Cloud Run (Region Zuerich, europe-west6).
#
# Voraussetzungen (einmalig): gcloud installiert und angemeldet (gcloud auth login), Billing im
# Projekt aktiv, Docker laeuft. Das Image wird lokal gebaut und in die Artifact Registry
# geschoben; Cloud Build wird nicht gebraucht.
#
# Aufruf aus dem Repository-Wurzelverzeichnis:
#   ./deploy/cloudrun.sh            bauen, pushen, deployen
#   ./deploy/cloudrun.sh --private  ohne oeffentlichen Zugriff (nur mit Google-Konto und IAM)
#
# Kosten: min-instances 0, also keine Kosten ohne Aufrufe; max-instances 3 begrenzt die Kosten
# bei Last. Mehrere Instanzen brauchen Session-Affinitaet, weil marimo den Zustand einer
# Sitzung im Prozess haelt (Vorschlag Serving: «zweite Replika mit Sticky Sessions»).
set -euo pipefail
cd "$(dirname "$0")/.."

PROJECT="${PROJECT:-noble-district-516809-p8}"
REGION="${REGION:-europe-west6}"
SERVICE="${SERVICE:-birdreports}"
REPOSITORY="${REPOSITORY:-birdreports}"
TAG="$(git rev-parse --short HEAD)$(git diff --quiet HEAD -- app build_out Dockerfile || echo -dirty)"
IMAGE="$REGION-docker.pkg.dev/$PROJECT/$REPOSITORY/app:$TAG"
ACCESS="--allow-unauthenticated"
[[ "${1:-}" == "--private" ]] && ACCESS="--no-allow-unauthenticated"

step() { printf '\n==== %s\n' "$*"; }

step "Projekt $PROJECT, Region $REGION, Image $IMAGE"
gcloud config set project "$PROJECT" >/dev/null

step "APIs aktivieren (Cloud Run, Artifact Registry)"
gcloud services enable run.googleapis.com artifactregistry.googleapis.com

step "Artifact Registry $REPOSITORY"
gcloud artifacts repositories describe "$REPOSITORY" --location "$REGION" >/dev/null 2>&1 ||
  gcloud artifacts repositories create "$REPOSITORY" --location "$REGION" \
    --repository-format docker --description "Abdeckungs-Explorer (DAENG Teil 2)"
gcloud auth configure-docker "$REGION-docker.pkg.dev" --quiet

step "Image bauen (linux/amd64) und pushen"
docker build --platform linux/amd64 -t "$IMAGE" .
docker push "$IMAGE"

step "Cloud Run deployen"
gcloud run deploy "$SERVICE" \
  --image "$IMAGE" --region "$REGION" --port 8080 \
  --cpu 1 --memory 1Gi --concurrency 20 \
  --min-instances 0 --max-instances 3 \
  --session-affinity --timeout 3600 \
  --labels "app=birdreports,course=daeng" \
  $ACCESS

URL="$(gcloud run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)')"
step "Healthcheck $URL/health"
curl -sf "$URL/health" && echo
echo "App: $URL"
