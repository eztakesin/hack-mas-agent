#!/usr/bin/env bash
# Deploy Snowglobe onto a Fly.io Sprite.
# Usage: ./scripts/deploy-sprite.sh <org-slug> [sprite-name]
# Requires: flyctl >= 0.5.34, logged in (`fly auth login`).
# Connectors (GitHub, OpenRouter) are added once in the dashboard:
#   organization -> Connectors -> Add connection, then grant this Sprite
#   access (name prefix or label). Keys never enter the Sprite.
set -euo pipefail

ORG="${1:?usage: deploy-sprite.sh <org-slug> [sprite-name]}"
SPRITE="${2:-snowglobe}"
REPO="https://github.com/eztakesin/hack-mas-agent.git"

echo "==> Creating Sprite '$SPRITE' in org '$ORG' (no-op if it exists)"
fly sprites create -o "$ORG" "$SPRITE" --skip-console --label hackmas:snowglobe || true

echo "==> Cloning / updating Snowglobe inside the Sprite"
fly sprites exec -o "$ORG" -s "$SPRITE" -- sh -lc "
  set -e
  if [ -d hack-mas-agent/.git ]; then
    cd hack-mas-agent && git pull --ff-only
  else
    git clone $REPO
    cd hack-mas-agent
  fi
  python3 -m unittest discover -s tests -v
"

echo "==> Registering the http service on port 8080"
fly sprites services register -o "$ORG" -s "$SPRITE" http --port 8080 \
  --cmd "cd ~/hack-mas-agent && python3 app.py"

echo "==> Connector status as seen from inside the Sprite"
fly sprites exec -o "$ORG" -s "$SPRITE" -- sh -lc \
  'sprite-env connectors find github --json; sprite-env connectors find openrouter --json' || true

echo "==> Sprite URL (private until you make the http service public)"
fly sprites url -o "$ORG" "$SPRITE"
echo "Done. If a connector shows 'available', add it in the dashboard and"
echo "grant access to Sprite '$SPRITE'; no redeploy is needed."
