#!/bin/sh
# Checks that a copy started with compose.tls.yaml only talks over TLS 1.2 or later (NFR-SEC5): ops/check-tls.sh [port]
set -u
port="${1:-8001}"; url="https://localhost:$port/login/"; cert="$(dirname "$0")/certs/fdirt.crt"; bad=0
say() { if [ "$2" = "$3" ]; then echo "ok    $1"; else echo "FAIL  $1 (got $2, wanted $3)"; bad=1; fi; }
code() { curl -s -o /dev/null -w '%{http_code}' --cacert "$cert" "$@"; }
say "TLS 1.2 works" "$(code --tlsv1.2 --tls-max 1.2 "$url")" 200
say "TLS 1.3 works" "$(code --tlsv1.3 "$url")" 200
say "TLS 1.1 is refused" "$(code --tlsv1.0 --tls-max 1.1 "$url")" 000
say "Plain HTTP shows nothing" "$(curl -s -o /dev/null -w '%{http_code}' "http://localhost:$port/login/")" 400
open_cookies=$(curl -s -D - -o /dev/null --cacert "$cert" "$url" | grep -i '^set-cookie' | grep -vci secure)
say "Every cookie is sent over HTTPS only" "$open_cookies" 0
exit $bad
