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

EXPOSE 8000

# Migrations need a live DB connection, so they run at container START, not
# build time. Bind to $PORT if the platform injects one (Railway, Render,
# etc.), falling back to 8000 for local `docker run`.
CMD sh -c "python manage.py migrate --noinput && daphne -b 0.0.0.0 -p ${PORT:-8000} homecuras.asgi:application"
