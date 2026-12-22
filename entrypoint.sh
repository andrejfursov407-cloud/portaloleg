#!/usr/bin/env sh
set -eu
flask --app app:create_app init-db
exec gunicorn --workers "${GUNICORN_WORKERS:-2}" \
  --threads "${GUNICORN_THREADS:-4}" \
  --timeout 120 \
  --access-logfile - \
  --error-logfile - \
  --bind 0.0.0.0:8000 'app:create_app()'
