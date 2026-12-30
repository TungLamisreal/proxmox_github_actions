FROM debian:12-slim AS machine
RUN apt-get update && apt-get install -y --no-install-recommends \
  ca-certificates curl dbus iproute2 iptables prometheus-node-exporter python3 python3-apt python3-requests systemd systemd-sysv
STOPSIGNAL SIGRTMIN+3
CMD ["/lib/systemd/systemd"]

FROM machine AS application
COPY --from=docker:29-dind /usr/local/bin/ /usr/local/bin/
COPY docker.service /etc/systemd/system/docker.service
RUN systemctl enable docker
VOLUME /var/lib/docker

FROM machine AS loadbalancer
RUN apt-get install -y --no-install-recommends keepalived nginx procps psmisc
