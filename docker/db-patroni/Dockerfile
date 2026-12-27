ARG PG_IMAGE=postgres:15-alpine
FROM ${PG_IMAGE}

RUN apk add --no-cache python3 py3-pip py3-psycopg2 \
    && python3 -m venv --system-site-packages /opt/patroni-venv \
    && /opt/patroni-venv/bin/pip install --no-cache-dir "patroni[etcd3]==4.0.6"

ENV PATH="/opt/patroni-venv/bin:${PATH}"
USER postgres
ENTRYPOINT ["/opt/patroni-venv/bin/patroni"]
CMD ["/etc/meowcloud/patroni.yml"]
