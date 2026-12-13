#!/usr/bin/with-contenv bashio
# MQTT-Zugangsdaten vom Mosquitto-Broker-Add-on (Service-Discovery) übernehmen
export MQTT_HOST="$(bashio::services mqtt 'host')"
export MQTT_PORT="$(bashio::services mqtt 'port')"
export MQTT_USER="$(bashio::services mqtt 'username')"
export MQTT_PASS="$(bashio::services mqtt 'password')"

bashio::log.info "Starte ABUS WINTECTO Bridge (Modus: $(bashio::config 'mode'))"
exec python3 -u /app/main.py
