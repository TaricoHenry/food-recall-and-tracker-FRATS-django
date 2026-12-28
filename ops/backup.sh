#!/bin/sh
# Copies the whole database to backups/fdirt-<date>.sql.gz. Safe to run while people are working.
set -eu
umask 077  # it holds customer details
cd "$(dirname "$0")/.."
mkdir -p backups
file="backups/fdirt-$(date +%Y-%m-%d-%H%M%S).sql.gz"
docker compose exec -T db sh -c 'mariadb-dump --single-transaction --triggers --routines -uroot -p"$MARIADB_ROOT_PASSWORD" "${1:-fdirt}"' sh "${FDIRT_DB:-fdirt}" > "$file.sql"
tail -c 200 "$file.sql" | grep -q "Dump completed" || { rm -f "$file.sql"; echo "The backup failed. Nothing was kept." >&2; exit 1; }
gzip -c "$file.sql" > "$file"
rm "$file.sql"
echo "Saved $file"
