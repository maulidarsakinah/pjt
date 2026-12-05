#!/bin/sh
set -eu

SUB_CONFIG="/app/subscriber/config.yaml"

cat <<EOF > "$SUB_CONFIG"
mqtt:
  host: "${SUB_BROKER_HOST:-127.0.0.1}"
  port: ${BROKER_PORT:-1883}
  topic: "${SUB_TOPIC:-data/flowmeter/bsolo/#}"
  qos: 0
  client_id: "${SUB_CLIENT_ID:-hydrotrack-pipeline-local}"
  keepalive: 60
  username: null
  password: null
  stale_threshold_seconds: ${STALE_THRESHOLD_SECONDS:-20}

buffer:
  sqlite_path: "/app/subscriber/buffer/hydrotrack_buffer.db"
  archive_dir: "/app/subscriber/archive"

normalization:
  mapping_path: "/app/subscriber/normalization_map.yaml"

aggregation:
  window_seconds: ${AGGREGATION_WINDOW_SECONDS:-60}
  device_interval_seconds: ${PUBLISH_INTERVAL:-5}
  check_interval_seconds: ${CHECK_INTERVAL_SECONDS:-5}
  incomplete_window_policy: "${INCOMPLETE_WINDOW_POLICY:-wait_next_cycle}"
  incomplete_window_max_age_seconds: ${INCOMPLETE_WINDOW_MAX_AGE_SECONDS:-180}

oracle:
  dsn: "${DB_CONNECT_STRING:-database:1521/FREEPDB1}"
  user: "${DB_USER:-pkl_app}"
  password: "${DB_PASSWORD:-LocalApp_2026!}"
  table_name: "${ORACLE_TABLE_NAME:-PKL_APP.tb_flow_lamongan}"
  pool_min: 1
  pool_max: 5
  pool_increment: 1
  instant_client_lib_dir: ${ORACLE_CLIENT_LIB_DIR:-null}

logging:
  level: "${LOG_LEVEL:-INFO}"
EOF

mosquitto -c /etc/mosquitto/mosquitto.conf &
MOSQUITTO_PID=$!

# Wait briefly for Mosquitto to bind port 1883
sleep 1

(cd /app/subscriber && exec python /app/subscriber/main.py) &
SUBSCRIBER_PID=$!

(cd /app/mqtt_lokal && exec python /app/mqtt_lokal/publisher.py) &
PUBLISHER_PID=$!

shutdown() {
  kill -TERM "$PUBLISHER_PID" "$SUBSCRIBER_PID" "$MOSQUITTO_PID" 2>/dev/null || true
  wait "$PUBLISHER_PID" "$SUBSCRIBER_PID" "$MOSQUITTO_PID" 2>/dev/null || true
  exit 0
}

trap shutdown INT TERM

while true; do
  for pid in "$MOSQUITTO_PID" "$SUBSCRIBER_PID" "$PUBLISHER_PID"; do
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "Process $pid exited unexpectedly, stopping mqtt_lokal..." >&2
      shutdown
    fi
  done
  sleep 2
done
