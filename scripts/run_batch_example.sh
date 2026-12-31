#!/usr/bin/env bash
# Template of the exact evaluation entrypoint used for the reported run.
# Fill in the env vars, then launch. One attempt per task; the harness
# owns env lifecycle + official scoring, the private Co-CUA service owns
# the whole agent loop (see docs/SERVICE_API.md).
set -euo pipefail
cd "$(dirname "$0")/.."

# --- required environment -------------------------------------------------
: "${OSWORLD_ROOT:?path to the pinned OSWorld-V2 checkout (task files + env code)}"
: "${COCUA_SERVICE_URL:?base URL of your private Co-CUA service}"
# COCUA_API_KEY                 optional bearer token for the service
# OSWORLD_CLIENT_PASSWORD       guest sudo password (provider-dependent)
# COCUA_ASK_BRIDGE_ADVERTISE_HOST  runner IP the service can reach (HITL tasks)

# Provider credentials (aliyun/docker/...) are configured the official
# OSWorld way; see $OSWORLD_ROOT docs for your provider.

python -m cocua.run_batch \
    --tasks-file scripts/tasks_example.json \
    --out "runs/batch_$(date +%Y%m%d_%H%M%S)" \
    --provider "${COCUA_PROVIDER:-aliyun}" \
    --concurrency 5 \
    --max-iters 500 \
    --wall-clock-secs 10800