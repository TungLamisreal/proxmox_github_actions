#!/bin/sh
grep -qs "^listen postgres_primary$" "$1" || exit 0
killall -0 haproxy
