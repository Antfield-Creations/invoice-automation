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
# Usage: source scripts/rclone-env.sh [--check]
#   --check verifies the session with `rclone lsd proton:` (retried: a fresh
#   2FA auth can transiently fail with Proton error 8002).
set -a
[ -f .env ] && source .env
set +a

: "${PROTON_USERNAME:?set PROTON_USERNAME}"
: "${PROTON_PASSWORD:?set PROTON_PASSWORD}"
: "${PROTON_TOTP_SECRET:?set PROTON_TOTP_SECRET}"

if ! rclone listremotes 2>/dev/null | grep -qx 'proton:'; then
  rclone config create proton protondrive \
    username "$PROTON_USERNAME" \
    password "$(rclone obscure "$PROTON_PASSWORD")" \
    otp_secret_key "$(rclone obscure "${PROTON_TOTP_SECRET// /}")"
fi

if [ "${1:-}" = "--check" ]; then
  ok=
  for attempt in 1 2 3; do
    if rclone lsd proton: > /dev/null 2>&1; then
      ok=1
      break
    fi
    echo "proton drive check failed (attempt $attempt/3)" >&2
    sleep 5
  done
  if [ -n "$ok" ]; then
    echo 'proton drive session OK'
  else
    echo 'proton drive session FAILED' >&2
    exit 1
  fi
fi
