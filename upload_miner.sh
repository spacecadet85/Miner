#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
git clone -q -b main "$PWD/Miner.bundle" "$tmp/repo"
cd "$tmp/repo"
git remote set-url origin git@github.com:spacecadet85/Miner.git
heads=$(git ls-remote --heads origin)
branch=main
if [[ -n "$heads" ]] && ! grep -Fxq "$(git rev-parse HEAD)"$'\trefs/heads/main' <<< "$heads"; then
    branch=miner-import-b8a6b43
fi
git push origin "HEAD:refs/heads/$branch"
test "$(git rev-parse HEAD)" = "$(git ls-remote origin "refs/heads/$branch" | cut -f1)"
echo "Verified https://github.com/spacecadet85/Miner/tree/$branch"
