#!/bin/sh
# Creates .env with a fresh SECRET_KEY. Never overwrites an existing one.
set -eu
cd "$(dirname "$0")"
if [ -e .env ]; then
  echo ".env already exists, leaving it alone."
  exit 0
fi
umask 077
key=$(openssl rand -base64 32 | tr '+/' '-_')
sed "s|^SECRET_KEY=.*|SECRET_KEY=$key|" .env.example > .env
echo "Created .env. Next: docker compose up -d --build && docker compose logs app"
