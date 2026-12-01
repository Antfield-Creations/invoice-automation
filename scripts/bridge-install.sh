#!/usr/bin/env bash
# Install Proton Mail Bridge from the official .deb (extracted, not installed,
# so no root is needed). Idempotent: skips the download when already present.
# Prints the path of the bridge binary.
set -euo pipefail

BRIDGE_VERSION="${BRIDGE_VERSION:-3.27.2}"
BRIDGE_ROOT="${BRIDGE_ROOT:-$HOME/.local/bridge}"
BRIDGE_BIN="$BRIDGE_ROOT/usr/lib/protonmail/bridge/bridge"

if [ -x "$BRIDGE_BIN" ]; then
  echo "$BRIDGE_BIN"
  exit 0
fi

DEB_URL="https://github.com/ProtonMail/proton-bridge/releases/download/v${BRIDGE_VERSION}/protonmail-bridge_${BRIDGE_VERSION}-1_amd64.deb"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
curl -fsSL "$DEB_URL" -o "$TMP/bridge.deb"
dpkg -x "$TMP/bridge.deb" "$BRIDGE_ROOT"
echo "$BRIDGE_BIN"
