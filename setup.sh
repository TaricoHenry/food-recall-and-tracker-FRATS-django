#!/bin/sh
# Creates .env with random secrets. Safe to run again: it never overwrites an existing file.
set -e
cd "$(dirname "$0")"
if [ -f .env ]; then echo ".env already exists, leaving it alone."; exit 0; fi
r() { openssl rand -hex "$1"; }
umask 077
cat > .env <<EOF
DJANGO_SECRET_KEY=$(r 32)
DB_PASSWORD=$(r 16)
DB_ROOT_PASSWORD=$(r 16)
# Password shared by all the fictional demo accounts:
DEMO_PASSWORD=demo-$(r 5)
EOF
echo "Created .env"
