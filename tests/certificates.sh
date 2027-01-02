#!/usr/bin/env bash
set -euo pipefail
export MSYS_NO_PATHCONV=1

cd "$1"
for authority in trusted unknown; do
  openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=$authority authority" -addext "keyUsage=keyCertSign,cRLSign" \
    -keyout "$authority-ca.key" -out "$authority-ca.pem" 2> /dev/null
done

issue() {
  openssl req -new -newkey rsa:2048 -nodes -subj "/CN=node" -keyout "$1.key" -out "$1.csr" 2> /dev/null
  printf 'subjectAltName=IP:%s\nextendedKeyUsage=serverAuth\n' "$3" > "$1.ext"
  openssl x509 -req -in "$1.csr" -CA "$2-ca.pem" -CAkey "$2-ca.key" -CAcreateserial -days 1 \
    -extfile "$1.ext" -out "$1.pem" 2> /dev/null
}

issue right trusted 127.0.0.1
issue wrong-name trusted 192.0.2.1
issue wrong-authority unknown 127.0.0.1
