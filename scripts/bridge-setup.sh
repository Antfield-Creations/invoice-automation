#!/usr/bin/env bash
# Prepare the headless keychain Bridge needs to unlock the mailbox without a
# desktop session: a local GPG key, a `pass` store initialised with it, and
# Bridge's keychain.json selecting the pass helper. Idempotent.
#
# Bridge resolves the pass store from the real user home (not $HOME), so this
# always operates on the real home even when Bridge itself runs with a custom
# HOME/BRIDGE_DATA.
set -euo pipefail

if ! gpg --list-secret-keys --with-colons 2>/dev/null | grep -q '^sec'; then
  gpg --batch --passphrase '' --quick-gen-key 'proton-bridge-headless <bridge@localhost>' rsa2048 encr never
fi
FPR=$(gpg --list-secret-keys --with-colons | awk -F: '/^fpr/ { print $10; exit }')

if [ ! -f "$HOME/.password-store/.gpg-id" ]; then
  pass init "$FPR"
fi

# keychain.json uses "preferred_keychain" (the "Helper" key is ignored by
# Bridge v3); "pass" selects the pass-based helper, usable headless.
KEYCHAIN_DIR="$HOME/.config/protonmail/bridge-v3"
mkdir -p "$KEYCHAIN_DIR"
printf '{\n  "preferred_keychain": "pass"\n}\n' > "$KEYCHAIN_DIR/keychain.json"

echo "bridge keychain ready (pass store for $FPR)"
