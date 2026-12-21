#!/usr/bin/env bash
# Exports the rclone protondrive remote config from PROTON_USERNAME /
# PROTON_PASSWORD / PROTON_TOTP_SECRET (taken from the environment or a local
# gitignored .env). rclone needs the secrets in its obscured form.
# Usage: source scripts/rclone-env.sh [--check]
#   --check additionally verifies the session with `rclone lsd proton:`
set -a
[ -f .env ] && source .env
set +a

: "${PROTON_USERNAME:?set PROTON_USERNAME}"
: "${PROTON_PASSWORD:?set PROTON_PASSWORD}"
: "${PROTON_TOTP_SECRET:?set PROTON_TOTP_SECRET}"

export RCLONE_CONFIG_PROTON_TYPE=protondrive
export RCLONE_CONFIG_PROTON_USERNAME="$PROTON_USERNAME"
export RCLONE_CONFIG_PROTON_PASSWORD="$(rclone obscure "$PROTON_PASSWORD")"
export RCLONE_CONFIG_PROTON_OTP_SECRET_KEY="$(rclone obscure "${PROTON_TOTP_SECRET// /}")"

if [ "${1:-}" = "--check" ]; then
  rclone lsd proton: > /dev/null && echo 'proton drive session OK'
fi
