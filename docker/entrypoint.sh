#!/bin/sh
set -e

if [ "$PRODUCTION" = "1" ]; then
  exec gunicorn core.asgi:application \
      --bind 0.0.0.0:8000 \
      --workers 5 \
      --timeout 30 \
      --worker-class uvicorn.workers.UvicornWorker

elif [ "$PRODUCTION" = "0" ]; then
  python manage.py runserver 0.0.0.0:8000
fi
