#!/usr/bin/env bash
set -Eeuo pipefail
MIGRATION_IMAGE="${1:?image that runs the migration}"
APP_IMAGE="${2:?image that serves the requests}"
VERSION="${3:?version that the application must report}"
NETWORK=meow-crud-ci
TOKEN=ci-ephemeral-token-123
PASSWORD=ci-only-postgres-password
SETTINGS=(-e DB_HOST=meow-pg-crud-ci -e DB_PORT=5432 -e DB_NAME=meowcloud_demo -e DB_USER=meowcrud -e "DB_PASSWORD=$PASSWORD")

cleanup() {
  docker rm -f meow-be-crud-ci meow-pg-crud-ci >/dev/null 2>&1 || true
  docker network rm "$NETWORK" >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker network create "$NETWORK" >/dev/null
docker run -d --rm --network "$NETWORK" --name meow-pg-crud-ci \
  -e "POSTGRES_PASSWORD=$PASSWORD" postgres:15-alpine >/dev/null
for _ in $(seq 1 60); do
  docker exec meow-pg-crud-ci pg_isready -q -h 127.0.0.1 && break
  sleep 1
done
docker exec meow-pg-crud-ci psql -q -U postgres -v ON_ERROR_STOP=1 \
  -c "CREATE ROLE meowcrud LOGIN PASSWORD '$PASSWORD'" -c "CREATE DATABASE meowcloud_demo OWNER meowcrud"

for attempt in first second; do
  docker run --rm --network "$NETWORK" "${SETTINGS[@]}" "$MIGRATION_IMAGE" migrate
  echo "OK: $attempt migration"
done

docker run -d --rm --network "$NETWORK" --name meow-be-crud-ci -p 127.0.0.1:18095:5000 \
  "${SETTINGS[@]}" -e "DEMO_TOKEN=$TOKEN" "$APP_IMAGE" >/dev/null

API=http://127.0.0.1:18095
for _ in $(seq 1 45); do
  curl -fsS "$API/db-health" >/dev/null 2>&1 && break
  sleep 1
done

curl -fsS "$API/health" | jq -e '.status == "UP"'
curl -fsS "$API/version" | jq -e --arg version "$VERSION" '.version == $version'
curl -fsS "$API/db-health" | jq -e '.status == "UP"'

unauthorized="$(curl -s -o /dev/null -w '%{http_code}' "$API/products")"
[[ "$unauthorized" == "401" ]] || { echo "::error::CRUD must require demo token"; exit 1; }

AUTH=(-H "X-Demo-Token: $TOKEN")
JSON=(-H "Content-Type: application/json")

category_id="$(curl -fsS "${AUTH[@]}" "$API/categories" | jq -er '.[0].id')"

product_body="$(jq -nc --argjson id "$category_id" '{category_id:$id,sku:"CI-SKU-001",name:"Sản phẩm CI",price:"125000.00",stock:5}')"
product_id="$(curl -fsS "${AUTH[@]}" "${JSON[@]}" -X POST -d "$product_body" "$API/products" | jq -er '.id')"

customer_body='{"name":"Khách hàng CI","email":"ci@example.test","phone":"0123456789"}'
customer_id="$(curl -fsS "${AUTH[@]}" "${JSON[@]}" -X POST -d "$customer_body" "$API/customers" | jq -er '.id')"

order_body="$(jq -nc --argjson c "$customer_id" --argjson p "$product_id" '{customer_id:$c,product_id:$p,quantity:2,status:"pending"}')"
order_id="$(curl -fsS "${AUTH[@]}" "${JSON[@]}" -X POST -d "$order_body" "$API/orders" | jq -er '.id')"

curl -fsS "${AUTH[@]}" "$API/stats" | jq -e '.products == 1 and .customers == 1 and .orders == 1'

product_update="$(jq -nc --argjson id "$category_id" '{category_id:$id,sku:"CI-SKU-001",name:"Sản phẩm CI cập nhật",price:"155000.00",stock:3}')"
curl -fsS "${AUTH[@]}" "${JSON[@]}" -X PUT -d "$product_update" "$API/products/$product_id" |
  jq -e '.stock == 3 and .name == "Sản phẩm CI cập nhật"'

report_unauthorized="$(curl -s -o /dev/null -w '%{http_code}' "$API/reports/low-stock?threshold=5")"
[[ "$report_unauthorized" == "401" ]] || { echo "::error::Report must require demo token"; exit 1; }
report_invalid="$(curl -s -o /dev/null -w '%{http_code}' "${AUTH[@]}" "$API/reports/low-stock?threshold=bad")"
[[ "$report_invalid" == "400" ]] || { echo "::error::Invalid report threshold must return 400"; exit 1; }
curl -fsS "${AUTH[@]}" "$API/reports/low-stock?threshold=5" |
  jq -e --argjson product "$product_id" '.threshold == 5 and .total == 1 and (.items | length) == 1 and .items[0].id == $product and .items[0].stock == 3'
curl -fsS "${AUTH[@]}" "$API/reports/low-stock?threshold=2" |
  jq -e '.threshold == 2 and .total == 0 and (.items | length) == 0'

order_update="$(jq -nc --argjson c "$customer_id" --argjson p "$product_id" '{customer_id:$c,product_id:$p,quantity:2,status:"paid"}')"
curl -fsS "${AUTH[@]}" "${JSON[@]}" -X PUT -d "$order_update" "$API/orders/$order_id" |
  jq -e '.status == "paid"'

conflict="$(curl -s -o /dev/null -w '%{http_code}' "${AUTH[@]}" -X DELETE "$API/products/$product_id")"
[[ "$conflict" == "409" ]] || { echo "::error::FK delete protection is missing"; exit 1; }

curl -fsS "${AUTH[@]}" -X DELETE "$API/orders/$order_id"
curl -fsS "${AUTH[@]}" -X DELETE "$API/products/$product_id"
curl -fsS "${AUTH[@]}" -X DELETE "$API/customers/$customer_id"
curl -fsS "${AUTH[@]}" "$API/stats" | jq -e '.products == 0 and .customers == 0 and .orders == 0'
echo "PASS: PostgreSQL CRUD Create/Read/Update/Delete, access token, FK protection, /db-health"
