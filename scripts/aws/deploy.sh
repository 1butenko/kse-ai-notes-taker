#!/bin/sh
# Deploy the backend on the EC2 host: check out a branch/tag/commit and restart the containers
# on its images. The Deploy workflow pushes them to GHCR first; for a commit it never built
# (e.g. running this by hand), they are built here instead, which is much slower.
#   sudo /opt/kse-notes/scripts/aws/deploy.sh [ref]   (default: main)
# Run it on the instance, e.g. through SSM Session Manager or `aws ssm send-command`.
set -eu

REF="${1:-main}"
cd "$(dirname "$0")/../.."

git fetch --prune origin
if git show-ref --verify --quiet "refs/remotes/origin/$REF"; then
  git checkout -B "$REF" "origin/$REF"
else
  git checkout --detach "$REF"
fi
GIT_SHA="$(git rev-parse HEAD)"
export GIT_SHA  # compose.prod.yaml passes it to the api; /health reports it.
echo "Deploying $GIT_SHA ($REF)"

# Secrets live in SSM Parameter Store (SecureString /kse-notes/env); refresh .env from it.
umask 077
aws ssm get-parameter --name "${ENV_PARAMETER:-/kse-notes/env}" --with-decryption \
  --query Parameter.Value --output text > .env.new
mv .env.new .env
umask 022

# Images are tagged with the full commit sha (.github/workflows/deploy.yml).
IMAGE_TAG="$GIT_SHA"
export IMAGE_TAG
if docker compose -f compose.prod.yaml pull --quiet; then
  docker compose -f compose.prod.yaml up -d --no-build --remove-orphans
else
  echo "No images for $GIT_SHA in the registry; building them here."
  docker compose -f compose.prod.yaml up -d --build --remove-orphans
fi
# Drop images (and old tags) no container uses, once they are a week old: room for rollbacks.
docker image prune -af --filter until=168h
docker builder prune -f --filter until=168h
docker compose -f compose.prod.yaml ps
