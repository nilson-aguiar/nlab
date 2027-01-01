#!/usr/bin/env bash
set -euo pipefail

# Ensure mise shims and local bin are in PATH
export PATH="$HOME/.local/share/mise/shims:$HOME/.local/bin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# Locate encrypted env file
if [ -f "$PLUGIN_DIR/secrets/openobserve-mcp.enc.env" ]; then
  SECRETS_FILE="$PLUGIN_DIR/secrets/openobserve-mcp.enc.env"
elif [ -f "$HOME/.gemini/config/openobserve-mcp.enc.env" ]; then
  SECRETS_FILE="$HOME/.gemini/config/openobserve-mcp.enc.env"
else
  echo "Error: openobserve-mcp.enc.env not found in $PLUGIN_DIR/secrets or $HOME/.gemini/config" >&2
  echo "Copy $PLUGIN_DIR/secrets/openobserve-mcp.env.example to $PLUGIN_DIR/secrets/openobserve-mcp.enc.env, fill in credentials, and encrypt with: sops -e -i $PLUGIN_DIR/secrets/openobserve-mcp.enc.env" >&2
  exit 1
fi

export SOPS_AGE_KEY_FILE="${SOPS_AGE_KEY_FILE:-$HOME/.config/sops/age/keys.txt}"

exec sops exec-env "$SECRETS_FILE" python3 "$SCRIPT_DIR/oo-mcp-proxy.py" "$@"
