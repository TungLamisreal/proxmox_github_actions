FROM debian:12
RUN apt-get update && apt-get install -y --no-install-recommends dbus libpam-systemd openssh-server systemd systemd-sysv \
  && rm -rf /var/lib/apt/lists/* /usr/sbin/policy-rc.d /etc/ssh/ssh_host_*
