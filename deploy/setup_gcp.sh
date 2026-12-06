#!/usr/bin/env bash
# Einmalige Einrichtung von Google Cloud fuer das automatische Deployment aus GitHub Actions.
#
# Legt an (alles idempotent, ein zweiter Lauf aendert nichts):
#   - APIs: Cloud Run, Artifact Registry, IAM Credentials
#   - Artifact Registry "birdreports" in europe-west6 fuer die Images
#   - Service-Konto "github-deployer" nur fuers Deployment, mit den Rollen
#     run.admin, artifactregistry.writer und serviceAccountUser auf dem Laufzeitkonto
#   - Workload Identity Federation: GitHub Actions meldet sich ohne gespeicherten Schluessel an,
#     und zwar nur aus dem Repository REPO und nur vom Branch main
#
# Am Ende stehen die zwei Werte, die als GitHub-Variablen (nicht Secrets) gesetzt werden:
#   GCP_WIF_PROVIDER, GCP_SERVICE_ACCOUNT
#
# Aufruf (angemeldet mit gcloud auth login, Rechte als Projektinhaber):
#   ./deploy/setup_gcp.sh
set -euo pipefail

PROJECT="${PROJECT:-noble-district-516809-p8}"
REGION="${REGION:-europe-west6}"
REPOSITORY="${REPOSITORY:-birdreports}"
REPO="${REPO:-zhaw-marc/birdreports}"          # GitHub owner/name
DEPLOYER="github-deployer"
POOL="github"
PROVIDER="github"

step() { printf '\n==== %s\n' "$*"; }

gcloud config set project "$PROJECT" >/dev/null
NUMBER="$(gcloud projects describe "$PROJECT" --format 'value(projectNumber)')"
SA="$DEPLOYER@$PROJECT.iam.gserviceaccount.com"
RUNTIME_SA="$NUMBER-compute@developer.gserviceaccount.com"   # Standardkonto von Cloud Run

step "APIs aktivieren"
gcloud services enable run.googleapis.com artifactregistry.googleapis.com \
  iamcredentials.googleapis.com

step "Artifact Registry $REPOSITORY ($REGION)"
gcloud artifacts repositories describe "$REPOSITORY" --location "$REGION" >/dev/null 2>&1 ||
  gcloud artifacts repositories create "$REPOSITORY" --location "$REGION" \
    --repository-format docker --description "Abdeckungs-Explorer (DAENG Teil 2)"

step "Service-Konto $SA"
gcloud iam service-accounts describe "$SA" >/dev/null 2>&1 ||
  gcloud iam service-accounts create "$DEPLOYER" --display-name "GitHub Actions Deployment"
for role in roles/run.admin roles/artifactregistry.writer; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:$SA" \
    --role "$role" --condition None >/dev/null
done
gcloud iam service-accounts add-iam-policy-binding "$RUNTIME_SA" \
  --member "serviceAccount:$SA" --role roles/iam.serviceAccountUser >/dev/null

step "Workload Identity Federation (nur $REPO, nur main)"
gcloud iam workload-identity-pools describe "$POOL" --location global >/dev/null 2>&1 ||
  gcloud iam workload-identity-pools create "$POOL" --location global \
    --display-name "GitHub Actions"
gcloud iam workload-identity-pools providers describe "$PROVIDER" --location global \
  --workload-identity-pool "$POOL" >/dev/null 2>&1 ||
  gcloud iam workload-identity-pools providers create-oidc "$PROVIDER" --location global \
    --workload-identity-pool "$POOL" --display-name "GitHub" \
    --issuer-uri "https://token.actions.githubusercontent.com" \
    --attribute-mapping "google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
    --attribute-condition "assertion.repository == '$REPO' && assertion.ref == 'refs/heads/main'"
gcloud iam service-accounts add-iam-policy-binding "$SA" \
  --role roles/iam.workloadIdentityUser \
  --member "principalSet://iam.googleapis.com/projects/$NUMBER/locations/global/workloadIdentityPools/$POOL/attribute.repository/$REPO" \
  >/dev/null

step "Fertig. Als GitHub-Variablen setzen (Settings > Secrets and variables > Actions > Variables):"
echo "GCP_WIF_PROVIDER=projects/$NUMBER/locations/global/workloadIdentityPools/$POOL/providers/$PROVIDER"
echo "GCP_SERVICE_ACCOUNT=$SA"
echo "oder mit gh:"
echo "  gh variable set GCP_WIF_PROVIDER --repo $REPO --body projects/$NUMBER/locations/global/workloadIdentityPools/$POOL/providers/$PROVIDER"
echo "  gh variable set GCP_SERVICE_ACCOUNT --repo $REPO --body $SA"
echo "Optional oeffentlicher Zugang: gh variable set CLOUD_RUN_PUBLIC --repo $REPO --body true"
