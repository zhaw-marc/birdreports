#!/usr/bin/env bash
# Deployment der App auf Google Cloud Run (Region Zuerich, europe-west6).
#
# Laeuft gleich in GitHub Actions (Job deploy, bei jedem Push auf main) und lokal. Die
# einmalige Einrichtung (APIs, Artifact Registry, Service-Konto) macht deploy/setup_gcp.sh.
#
#   ./deploy/cloudrun.sh                     bauen, pushen, deployen, nicht oeffentlich
#   CLOUD_RUN_PUBLIC=true ./deploy/cloudrun.sh   zusaetzlich oeffentlich erreichbar
#
# Nicht oeffentlich heisst: Aufruf nur mit Google-Konto und IAM-Rolle run.invoker, etwa ueber
#   gcloud run services proxy birdreports --region europe-west6 --port 8080
#
# Kosten: min-instances 0, also keine Kosten ohne Aufrufe; max-instances 3 begrenzt sie bei
# Last. Mehrere Instanzen brauchen Session-Affinitaet, weil marimo den Zustand einer Sitzung
# im Prozess haelt.
set -euo pipefail
cd "$(dirname "$0")/.."

PROJECT="${PROJECT:-noble-district-516809-p8}"
REGION="${REGION:-europe-west6}"
SERVICE="${SERVICE:-birdreports}"
REPOSITORY="${REPOSITORY:-birdreports}"
TAG="${GITHUB_SHA:-$(git rev-parse HEAD)}"
TAG="${TAG:0:12}"
if [[ -z "${GITHUB_SHA:-}" ]] && ! git diff --quiet HEAD -- app build_out Dockerfile; then
  TAG="$TAG-dirty"
fi
IMAGE="$REGION-docker.pkg.dev/$PROJECT/$REPOSITORY/app:$TAG"
if [[ "${CLOUD_RUN_PUBLIC:-false}" == "true" ]]; then
  ACCESS="--allow-unauthenticated"
else
  ACCESS="--no-allow-unauthenticated"
fi

step() { printf '\n==== %s\n' "$*"; }

step "Projekt $PROJECT, Region $REGION, Image $IMAGE, Zugang $ACCESS"
gcloud auth configure-docker "$REGION-docker.pkg.dev" --quiet

step "Image bauen (linux/amd64) und pushen"
docker build --platform linux/amd64 -t "$IMAGE" .
docker push "$IMAGE"

step "Cloud Run deployen"
gcloud run deploy "$SERVICE" --project "$PROJECT" \
  --image "$IMAGE" --region "$REGION" --port 8080 \
  --cpu 1 --memory 1Gi --concurrency 20 \
  --min-instances 0 --max-instances 3 \
  --session-affinity --timeout 3600 \
  --labels "app=birdreports,course=daeng" \
  $ACCESS

URL="$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" \
  --format 'value(status.url)')"
echo "App: $URL"
if [[ "${CLOUD_RUN_PUBLIC:-false}" == "true" ]]; then
  step "Healthcheck $URL/health"
  curl -sf --retry 5 --retry-delay 3 "$URL/health" && echo
fi
