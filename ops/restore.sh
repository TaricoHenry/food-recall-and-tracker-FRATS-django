#!/bin/sh
# Replaces ALL current data with a backup: ops/restore.sh backups/fdirt-....sql.gz
set -eu
cd "$(dirname "$0")/.."
file="${1:?Name the backup file to restore}"
db="${FDIRT_DB:-fdirt}"
gzip -t "$file"
if [ "${FDIRT_YES:-}" != 1 ]; then
  printf 'This replaces everything in %s with %s. Type yes to go on: ' "$db" "$file"
  read -r answer
  [ "$answer" = yes ] || { echo "Nothing was changed."; exit 1; }
fi
[ "$db" = fdirt ] && docker compose stop web
docker compose exec -T db sh -c 'mariadb -uroot -p"$MARIADB_ROOT_PASSWORD" -e "DROP DATABASE IF EXISTS \`$1\`; CREATE DATABASE \`$1\` CHARACTER SET utf8mb4"' sh "$db"
gunzip -c "$file" | docker compose exec -T db sh -c 'mariadb -uroot -p"$MARIADB_ROOT_PASSWORD" "$1"' sh "$db"
[ "$db" = fdirt ] && docker compose start web
echo "Restored $db from $file"
