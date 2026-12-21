#!/usr/bin/env bash
# One-time login of Proton Mail Bridge via its CLI. Credentials come from the
# environment or the local gitignored .env (PROTON_USERNAME / PROTON_PASSWORD
# / PROTON_TOTP_SECRET); the TOTP code is computed from the secret. After login
# the session persists in Bridge's data dir under the real home, so
# `bridge --noninteractive` (make bridge-up) works headless from then on.
# Run scripts/bridge-setup.sh once first (headless keychain).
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
# Bridge data lives under the real home: the headless keychain (pass store)
# is resolved from there, not from $HOME overrides.
BRIDGE_DATA="${BRIDGE_DATA:-$HOME}"
mkdir -p "$BRIDGE_DATA"

# Fake a pty so the CLI uses its prompt flow instead of launching a browser
printf 'login\n%s\n%s\n%s\n' "$PROTON_USERNAME" "$PROTON_PASSWORD" "$TOTP" \
  | script -qec "env LD_LIBRARY_PATH=$(dirname "$BRIDGE_BIN") HOME=$BRIDGE_DATA $BRIDGE_BIN --cli" /dev/null
