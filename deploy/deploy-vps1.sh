#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
vps_host="${VPS_HOST:-salvium-deploy@179.66.135.211}"
staging_root=/var/lib/salvium-deploy/docs
release_id="$(date -u +%Y%m%dT%H%M%SZ)-$(git -C "$repo_root" rev-parse --short=12 HEAD)"

if [[ -n "$(git -C "$repo_root" status --porcelain --untracked-files=normal)" ]]; then
  printf 'Refusing to deploy a documentation worktree with uncommitted files.\n' >&2
  exit 1
fi

build_root="$(mktemp -d "${TMPDIR:-/tmp}/salvium-docs-deploy.XXXXXX")"
cleanup() {
  chmod -R u+w "$build_root" 2>/dev/null || true
  rm -rf -- "$build_root"
}
trap cleanup EXIT

python3 -m venv "$build_root/venv"
"$build_root/venv/bin/pip" install \
  --disable-pip-version-check --require-hashes -r "$repo_root/requirements.lock"
"$build_root/venv/bin/pip" check

(
  cd "$repo_root"
  NO_MKDOCS_2_WARNING=1 "$build_root/venv/bin/mkdocs" \
    build --strict --site-dir "$build_root/site"
  python3 scripts/verify_site.py "$build_root/site"
)

ssh "$vps_host" \
  "set -e; umask 027; rm -rf '$staging_root/current'; install -d -m 0750 '$staging_root/current'"
rsync --archive --delete --delay-updates "$build_root/site/" "$vps_host:$staging_root/current/"
printf '%s\n' "$release_id" | ssh "$vps_host" "cat >'$staging_root/.release-id'"
ssh "$vps_host" 'sudo -n /usr/local/sbin/publish-salvium-docs'

printf 'Deployed documentation release %s through %s\n' "$release_id" "$vps_host"
