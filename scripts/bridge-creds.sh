#!/usr/bin/env bash
# Log in to Proton Mail Bridge and print IMAP/SMTP credentials as NAME=value
# lines. All logic (TOTP, pty session, credential parsing, retries) lives in
# src/invoice_automation/bridge.py — this script is a thin wrapper.
#
# Usage:
#   eval "$(bash scripts/bridge-creds.sh)"          # locally
#   bash scripts/bridge-creds.sh >> "$GITHUB_ENV"   # in CI
#
# Run BEFORE `make bridge-up` (or after `make bridge-down`): Bridge allows
# only one instance, and the login+info session must run in the same process.
# Requires a PAID Proton plan (free plan: auth error 10004).
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; [ -f .env ] && source .env; set +a
: "${PROTON_USERNAME:?}"; : "${PROTON_PASSWORD:?}"; : "${PROTON_TOTP_SECRET:?}"

exec uv run python src/bridge_main.py
