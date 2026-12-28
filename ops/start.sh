#!/bin/sh
set -e
python manage.py migrate --noinput
exec gunicorn config.wsgi --bind 0.0.0.0:8000 --workers "${WEB_WORKERS:-4}" --threads "${WEB_THREADS:-8}" \
  --worker-tmp-dir /dev/shm --timeout 60 --keep-alive 30 --access-logfile -
