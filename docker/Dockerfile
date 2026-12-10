FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY ./requirements.txt .

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc \
    pkg-config \
    libxml2-dev \
    libxmlsec1-dev \
    libxmlsec1-openssl \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir -r requirements.txt gunicorn gevent packaging

EXPOSE 8000

# Run migrations and server at entrypoint
ENTRYPOINT ./docker/entrypoint.sh
