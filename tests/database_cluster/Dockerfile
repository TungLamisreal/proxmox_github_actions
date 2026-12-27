FROM debian:12-slim AS guest
RUN apt-get update && apt-get install -y --no-install-recommends adduser python3 python3-apt && rm -rf /var/lib/apt/lists/* && touch -d @1 /var/lib/apt/lists

FROM debian:12-slim
RUN apt-get update && apt-get install -y --no-install-recommends etcd-server etcd-client haproxy
