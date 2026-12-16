#!/bin/sh
set -eu
umask 077
touch .env
for key in POSTGRES_PASSWORD APP_PASSWORD JWT_SECRET; do
    if ! grep -q "^$key=" .env; then
        secret=$(openssl rand -hex 24)
        printf '\n%s=%s\n' "$key" "$secret" >> .env
    fi
done
