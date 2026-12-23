#!/usr/bin/env bash
# Ensures a file-based rclone 'proton' remote for Proton Drive, so the session
# token persists in ~/.config/rclone/rclone.conf and is reused by every rclone
# call within a run. Env-var-only config cannot save tokens: every call then
# re-authenticates with 2FA, and Proton starts rejecting the repeated logins
# (auth error 8002) after a few attempts in a short window.
#
# The remote is created from PROTON_USERNAME / PROTON_PASSWORD /
# PROTON_TOTP_SECRET (environment or gitignored .env) when missing; the first
# rclone command then authenticates and stores the token in the config file.
# NOTE: the config file contains the reversibly-obscured password and TOTP
# secret — do not commit it or store it in the CI cache; each CI run does one
# fresh 2FA auth instead.
#
# Remote creation and session check logic lives in src/invoice_automation/drive.py
# (with tenacity retries); this script handles env sourcing and delegation.
#
# Usage: source scripts/rclone-env.sh [--check]
#   --check verifies the session with `rclone lsd proton:` (retried via tenacity)
set -a
[ -f .env ] && source .env
set +a

: "${PROTON_USERNAME:?set PROTON_USERNAME}"
: "${PROTON_PASSWORD:?set PROTON_PASSWORD}"
: "${PROTON_TOTP_SECRET:?set PROTON_TOTP_SECRET}"

_SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ "${1:-}" = "--check" ]; then
  uv run --project "$_SCRIPT_DIR/.." python "$_SCRIPT_DIR/../src/drive_main.py" --check
else
  uv run --project "$_SCRIPT_DIR/.." python "$_SCRIPT_DIR/../src/drive_main.py"
fi
unset _SCRIPT_DIR
