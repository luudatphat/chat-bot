#!/bin/sh
set -eu

project_dir=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
mkdir -p "$project_dir/logs"

# The fixed name prevents overlapping runs on the same Docker host.
exec docker run --rm \
    --name "${SYNC_CONTAINER_NAME:-knowledge-sync-daily}" \
    --user "$(id -u):$(id -g)" \
    --env-file "$project_dir/.env" \
    --mount "type=bind,source=$project_dir/logs,target=/app/logs" \
    "${SYNC_IMAGE:-knowledge-sync:local}" "$@"
