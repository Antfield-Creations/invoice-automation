#!/usr/bin/env bash
# Log in to Proton Mail Bridge via its CLI (TOTP computed from PROTON_TOTP_SECRET)
# and print the Bridge-generated IMAP/SMTP credentials as NAME=value lines:
#   eval "$(bash scripts/bridge-creds.sh)"          # locally
#   bash scripts/bridge-creds.sh >> "$GITHUB_ENV"   # in CI
# login and info must run in the SAME CLI session because the mailbox unlock is
# per-process. Bridge allows only one instance, so run this BEFORE `make
# bridge-up` (or after `make bridge-down`). The daemon started afterwards
# re-unlocks from the keychain (pass), so the printed credentials stay valid.
# Requires a PAID Proton plan (free plan: auth error 10004).
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; [ -f .env ] && source .env; set +a
: "${PROTON_USERNAME:?}"; : "${PROTON_PASSWORD:?}"; : "${PROTON_TOTP_SECRET:?}"

TOTP=$(uv run python -c "
import base64, hashlib, hmac, struct, time, os
key = base64.b32decode(os.environ['PROTON_TOTP_SECRET'].replace(' ', '').upper())
c = int(time.time()) // 30
d = hmac.new(key, struct.pack('>Q', c), hashlib.sha1).digest()
o = d[-1] & 0x0F
print(str((struct.unpack('>I', d[o:o+4])[0] & 0x7FFFFFFF) % 10**6).zfill(6))
")

BRIDGE_BIN="${BRIDGE_BIN:-$HOME/.local/bridge/usr/lib/protonmail/bridge/bridge}"
# Bridge data lives under the real home (see bridge-login.sh).
BRIDGE_DATA="${BRIDGE_DATA:-$HOME}"
# The raw CLI output contains the generated app password: keep it outside the
# repository, in the user cache dir.
CACHE_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/invoice-automation"
mkdir -p "$CACHE_DIR"

RAW="$CACHE_DIR/bridge-info-raw.txt"

# Precheck: the binary must start at all (a missing system library kills the
# CLI silently otherwise, which surfaces only as a broken pipe below).
if ! env LD_LIBRARY_PATH="$(dirname "$BRIDGE_BIN")" HOME="$BRIDGE_DATA" "$BRIDGE_BIN" --version > /dev/null 2>&1; then
  echo "bridge binary $BRIDGE_BIN failed to start (missing system libraries?)" >&2
  env LD_LIBRARY_PATH="$(dirname "$BRIDGE_BIN")" HOME="$BRIDGE_DATA" "$BRIDGE_BIN" --version 2>&1 | tail -5 >&2 || true
  exit 1
fi

# Fake a pty so the CLI uses its prompt flow instead of launching a browser.
# login (re)unlocks the mailbox in this process; info then prints the local
# IMAP/SMTP credentials.
{ printf 'login\n%s\n%s\n%s\n' "$PROTON_USERNAME" "$PROTON_PASSWORD" "$TOTP"
  sleep "${BRIDGE_LOGIN_WAIT:-25}"
  printf 'info %s\n' "$PROTON_USERNAME"
  sleep "${BRIDGE_INFO_WAIT:-20}"
  printf 'exit\n'
} | script -qec "env LD_LIBRARY_PATH=$(dirname "$BRIDGE_BIN") HOME=$BRIDGE_DATA $BRIDGE_BIN --cli" /dev/null \
  > "$RAW" 2>&1 || true

# Strip pty echo/control chars, then extract the credential blocks.
CLEAN=$(tr -d '\000\b' < "$RAW" | sed 's/\x1b\[[0-9;]*[a-zA-Z]//g' | tr -s '\r' '\n' | grep -vE '^\s*$')

# The info block lists Username/Password twice (IMAP block first, SMTP second).
# Real output lines start at column 0; pty echo of the typed command carries a
# ">>> " prompt prefix, so anchor on that to avoid parsing echoed fragments.
mapfile -t USERS < <(printf '%s\n' "$CLEAN" | grep -E '^Username:  \S' | sed 's/^Username: *//')
mapfile -t PASSES < <(printf '%s\n' "$CLEAN" | grep -E '^Password:  \S' | sed 's/^Password: *//')

if [ "${#USERS[@]}" -ge 2 ] && [ "${#PASSES[@]}" -ge 2 ]; then
  # Plain NAME=value lines: usable with `eval "$(...)"` locally and appended
  # straight to $GITHUB_ENV in CI. Bridge app passwords are URL-safe tokens
  # ([A-Za-z0-9_-]), so no quoting is needed.
  printf 'BRIDGE_IMAP_USER=%s\n' "${USERS[0]}"
  printf 'BRIDGE_IMAP_PASS=%s\n' "${PASSES[0]}"
  printf 'BRIDGE_SMTP_USER=%s\n' "${USERS[1]}"
  printf 'BRIDGE_SMTP_PASS=%s\n' "${PASSES[1]}"
else
  echo "could not parse bridge credentials from $RAW" >&2
  # Dump the CLI output (redacted) so CI logs show the actual failure reason.
  # Masks the typed username/password/TOTP echo and the generated credentials.
  echo "--- redacted bridge CLI output (tail) ---" >&2
  tail -60 "$RAW" | tr -d '\000\b' | sed 's/\x1b\[[0-9;]*[a-zA-Z]//g' | tr -s '\r' '\n' \
    | sed -E 's/(Username|Password|Two factor code):.*/\1: ***/' >&2
  exit 1
fi
