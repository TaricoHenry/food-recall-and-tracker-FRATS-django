#!/bin/sh
# Self-signed certificate for local demonstrations. Browsers will warn about it.
set -e
cd "$(dirname "$0")"
mkdir -p certs
openssl req -x509 -newkey rsa:2048 -nodes -days 365 -subj "/CN=localhost" \
  -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" -keyout certs/fdirt.key -out certs/fdirt.crt
