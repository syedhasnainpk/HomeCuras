FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# System deps for psycopg2 / Pillow
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Collected at build time (needs SECRET_KEY only, not a live DB).
RUN python manage.py collectstatic --noinput

EXPOSE 10000

# Migrations need a live DB connection, so they run at container START, not
# build time. Bind to $PORT if the platform injects one (Railway auto-sets
# it; Render doesn't — it expects port 10000 by default, hence the fallback).
CMD sh -c "python manage.py migrate --noinput && daphne -b 0.0.0.0 -p ${PORT:-10000} homecuras.asgi:application"
