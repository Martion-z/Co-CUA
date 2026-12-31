#!/usr/bin/env bash
# Infra check: boot one env, roundtrip the guest controller, no agent call.
# Use this first to verify provider credentials + OSWORLD_ROOT wiring.
set -euo pipefail
cd "$(dirname "$0")/.."

: "${OSWORLD_ROOT:?set OSWORLD_ROOT to your pinned OSWorld-V2 checkout}"

python -m cocua.run_task task_001 \
    --out runs/smoke_task_001 \
    --provider "${COCUA_PROVIDER:-aliyun}" \
    --cache-dir runs/smoke_task_001/cache \
    --smoke