#!/usr/bin/env bash
# One-time login of Proton Mail Bridge via its CLI. All logic (TOTP, pty
# session) lives in src/bridge_login_main.py — this script is a thin wrapper.
#
# After login the session persists in Bridge's data dir under the real home,
# so `bridge --noninteractive` (make bridge-up) works headless from then on.
# Run scripts/bridge-setup.sh once first (headless keychain).
# Requires a PAID Proton plan (free plan: auth error 10004).
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; [ -f .env ] && source .env; set +a
: "${PROTON_USERNAME:?}"; : "${PROTON_PASSWORD:?}"; : "${PROTON_TOTP_SECRET:?}"

exec uv run python src/bridge_login_main.py
