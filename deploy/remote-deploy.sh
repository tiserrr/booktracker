#!/usr/bin/env bash
# Runs on the VPS as `deploy`, started by .github/workflows/deploy.yml:
#   echo "$GITHUB_TOKEN" | ssh deploy@host bash /opt/books/deploy/remote-deploy.sh <sha>
# The GHCR token arrives on stdin only. The workflow has already copied compose.yaml and deploy/* into /opt/books.
# The edge (its compose file, base Caddyfile, other apps' site files) is never touched: only /opt/edge/sites/books.caddy.
set -euo pipefail

app_dir=/opt/books
edge_dir=/opt/edge
site="$edge_dir/sites/books.caddy"
repo=ghcr.io/tiserrr/booktracker

sha="${1:?usage: remote-deploy.sh <commit-sha> (GHCR token on stdin)}"
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || { echo "refusing: not a full commit SHA" >&2; exit 1; }

edge_container=edge-caddy-1
edge_exec() { docker exec "$edge_container" "$@"; }
[ "$(docker inspect -f '{{.State.Running}}' "$edge_container" 2>/dev/null)" = true ] \
  || { echo "the edge Caddy ($edge_container) is not running" >&2; exit 1; }

cd "$app_dir"
[ -f .env ] || { echo "missing $app_dir/.env (BT_SECRET_KEY)" >&2; exit 1; }
grep -q '^BT_SECRET_KEY=.\{32,\}' .env || { echo "$app_dir/.env: BT_SECRET_KEY missing or too short" >&2; exit 1; }

# 1. image. The GHCR login goes into a throwaway Docker config, so the deploy user's shared login (other apps'
# deploys use it too) is never read, overwritten or logged out. The CLI plugins (compose) are linked in.
DOCKER_CONFIG="$(mktemp -d)"
export DOCKER_CONFIG
trap 'rm -rf "$DOCKER_CONFIG"' EXIT
[ -d "$HOME/.docker/cli-plugins" ] && ln -s "$HOME/.docker/cli-plugins" "$DOCKER_CONFIG/cli-plugins"
docker login ghcr.io -u github --password-stdin >/dev/null
previous_sha="$(sed -n 's/^IMAGE_TAG=//p' image.env 2>/dev/null | head -n1 || true)"
printf 'IMAGE_TAG=%s\n' "$sha" > image.env
compose=(docker compose --env-file image.env -f compose.yaml)
"${compose[@]}" pull --quiet
"${compose[@]}" up -d --no-build --remove-orphans

# 2. wait for the app (migrations run before uvicorn starts)
probe=(python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)")
for _ in $(seq 40); do
  "${compose[@]}" exec -T web "${probe[@]}" 2>/dev/null && break
  sleep 3
done
"${compose[@]}" exec -T web "${probe[@]}" \
  || { echo "web did not become healthy" >&2; "${compose[@]}" ps; "${compose[@]}" logs --tail 50 web; exit 1; }

# 3. edge site: back up, replace, validate, reload; restore the backup on any failure
cp deploy/books.caddy.template "$site.new"
had_old=0
if [ -f "$site" ]; then cp -p "$site" "$site.bak"; had_old=1; fi
mv "$site.new" "$site"
if edge_exec caddy validate --config /etc/caddy/Caddyfile >/dev/null && edge_exec caddy reload --config /etc/caddy/Caddyfile; then
  rm -f "$site.bak"
else
  echo "edge validate/reload failed; restoring the previous books.caddy" >&2
  if [ "$had_old" = 1 ]; then mv "$site.bak" "$site"; edge_exec caddy reload --config /etc/caddy/Caddyfile || true
  else rm -f "$site"; fi
  exit 1
fi

# 4. keep only this release's image and the one it replaced (rollback: edit image.env, then `up -d`)
docker image ls --format '{{.Repository}}:{{.Tag}}' | while IFS= read -r ref; do
  [ "${ref%:*}" = "$repo" ] || continue
  tag="${ref##*:}"
  [ "$tag" = "$sha" ] || [ "$tag" = "${previous_sha:-$sha}" ] || docker image rm "$ref" >/dev/null || true
done
echo "deployed $sha"
