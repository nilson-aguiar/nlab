#!/usr/bin/env bash
set -euo pipefail

# Ensure mise shims and local bin are in PATH
export PATH="$HOME/.local/share/mise/shims:$HOME/.local/bin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_DIR="$(cd "$SCRIPT_DIR/../../.." && pwd)"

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

if [ $# -lt 1 ]; then
  echo "Usage: oo-api.sh <endpoint> [curl_options...]" >&2
  echo "Example: oo-api.sh /api/default/streams" >&2
  echo "Example: oo-api.sh /api/{org}/_search -d '{\"query\":{\"sql\":\"SELECT * FROM k8s LIMIT 5\",\"start_time\":...,\"end_time\":...}}'" >&2
  exit 1
fi

export OO_REQ_ENDPOINT="$1"
shift

# Serialize remaining arguments to JSON array
export OO_REQ_ARGS_JSON="$(python3 -c 'import sys, json; print(json.dumps(sys.argv[1:]))' "$@")"

exec sops exec-env "$SECRETS_FILE" python3 "$SCRIPT_DIR/oo-client.py"
