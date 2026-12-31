#!/bin/sh
# Starts as root only to give the data folder to PUID:PGID, then drops privileges.
set -e
PUID="${PUID:-1000}"
PGID="${PGID:-1000}"

if [ "$(id -u)" = 0 ]; then
  mkdir -p /data/users /data/bios /data/cache
  chown "$PUID:$PGID" /data /data/users /data/bios /data/cache
  for db in /data/portal.db*; do
    if [ -e "$db" ]; then chown "$PUID:$PGID" "$db"; fi
  done
  chmod 775 /data/bios  # so the admin group can drop files in
  export HOME=/tmp
  exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups -- "$@"
fi
exec "$@"
