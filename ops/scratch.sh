#!/bin/sh
# Starts the app on a throwaway database (test_fdirt), for browser and load tests.
set -e
python - <<'P'
import os, MySQLdb
c = MySQLdb.connect(host=os.environ["DB_HOST"], user=os.environ["DB_USER"], password=os.environ["DB_PASSWORD"]).cursor()
c.execute("DROP DATABASE IF EXISTS test_fdirt")
c.execute("CREATE DATABASE test_fdirt CHARACTER SET utf8mb4")
P
python manage.py migrate --noinput -v 0
python manage.py seed_demo
if [ -n "$LOAD_BATCHES" ]; then python manage.py seed_load "$LOAD_BATCHES"; fi
exec gunicorn config.wsgi --bind 0.0.0.0:8000 --workers "${WEB_WORKERS:-4}" --threads "${WEB_THREADS:-8}" --worker-tmp-dir /dev/shm --timeout 60 --keep-alive 30
