#!/usr/bin/env bash
# Prepare local files. Creates what is missing; never replaces, moves or migrates.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
set -C # Redirections refuse to overwrite an existing file.

fail() { printf 'GUKO: %s\n' "$*" >&2; exit 1; }
exists() { [[ -e $1 || -L $1 ]]; }
# Root bypasses -w, so also require a write bit.
writable() { [[ -w $1 ]] && (( 8#$(stat -c %a "$1") & 0222 )); }

# Installs made before the ./data directory keep their layout.
if ! exists data/servers.json && exists servers.json; then
  layout=legacy root=. compose=docker-compose.legacy.example.yml
else
  layout=data root=data compose=docker-compose.example.yml
fi
[[ ! -f docker-compose.yml ]] || compose=docker-compose.yml

dirs=("$root"/{keys,media,results,tmp} fonts)
[[ $layout = legacy ]] || dirs=(data "${dirs[@]}")

# Check everything first, so a problem leaves the directory unchanged.
for dir in "${dirs[@]}"; do
  exists "$dir" || continue
  [[ -d $dir ]] || fail "$dir must be a directory"
  [[ $dir = fonts ]] || writable "$dir" || fail "$dir is not writable"
done
for file in .env "$root/servers.json" "$root/history.json"; do
  exists "$file" || continue
  if [[ -d $file ]]; then
    fail "$file is a directory (Docker creates one when a mounted file is missing). Stop the container, check its contents, remove it yourself, then run this script again."
  fi
  [[ -f $file && -r $file ]] || fail "$file must be a readable regular file"
  [[ $file = .env ]] || writable "$file" || fail "$file is not writable"
done

if ! exists .env; then
  template=.env.example
  [[ -f $template ]] || template=default.env.example
  [[ -f $template ]] || fail 'missing .env.example'
  cat "$template" > .env
fi
mkdir -p "${dirs[@]}"
exists "$root/servers.json" || printf '{"servers": []}\n' > "$root/servers.json"
exists "$root/history.json" || printf '[]\n' > "$root/history.json"

if [[ $layout = legacy ]]; then
  echo 'Existing layout (./servers.json) found. It stays supported; nothing was moved.'
  echo 'Keep using your current compose file.'
fi
cat <<MSG
GUKO files are ready. Existing files were not changed.

1. Edit .env: BOT_TOKEN, ALLOWED_USERS, ADMIN_USERS.
2. Start the released image:  docker compose -f $compose up -d
   Or build this checkout:    make up
3. In a private chat with your bot, send /addserver.
MSG
