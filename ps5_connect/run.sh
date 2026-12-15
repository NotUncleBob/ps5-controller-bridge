#!/command/with-contenv bashio
set -e

if [ -n "${SUPERVISOR_TOKEN:-}" ]; then
    export INGRESS_PORT="$(bashio::app.ingress_port)"
fi

exec python3 -u /app/host/server.py
