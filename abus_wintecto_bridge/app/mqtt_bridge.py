"""MQTT-Seite: Home-Assistant-Discovery, Befehle, Status, RAW-Debug-Topics."""
from __future__ import annotations

import asyncio
import json
import logging

import paho.mqtt.client as mqtt

from ble_device import WintectoDevice
from config import Config, DeviceConfig, parse_hex_frames

_LOG = logging.getLogger(__name__)

BASE = "abus_wintecto"
DISCOVERY = "homeassistant"
BRIDGE_AVAIL = f"{BASE}/bridge/status"

POS_LABELS = {"closed": "Geschlossen", "open": "Offen", "tilt": "Gekippt"}
LABEL_POS = {v: k for k, v in POS_LABELS.items()}


class MqttBridge:
    def __init__(self, cfg: Config, loop: asyncio.AbstractEventLoop) -> None:
        self.cfg = cfg
        self.loop = loop
        self.devices: dict[str, WintectoDevice] = {}
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="abus_wintecto_bridge")
        if cfg.mqtt_user:
            self.client.username_pw_set(cfg.mqtt_user, cfg.mqtt_pass)
        self.client.will_set(BRIDGE_AVAIL, "offline", retain=True)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message

    # --------------------------------------------------------------- Setup
    def start(self) -> None:
        _LOG.info("Verbinde MQTT %s:%s", self.cfg.mqtt_host, self.cfg.mqtt_port)
        self.client.connect(self.cfg.mqtt_host, self.cfg.mqtt_port, keepalive=60)
        self.client.loop_start()

    def stop(self) -> None:
        self.client.publish(BRIDGE_AVAIL, "offline", retain=True)
        self.client.loop_stop()
        self.client.disconnect()

    def add_device(self, dev: WintectoDevice) -> None:
        self.devices[dev.cfg.uid] = dev
        dev.raw_listener = lambda uuid, data, uid=dev.cfg.uid: self.publish(
            f"{BASE}/{uid}/raw/notify", json.dumps({"char": uuid, "hex": data.hex()})
        )

    def _on_connect(self, client, _userdata, _flags, reason_code, _props) -> None:
        if reason_code.is_failure:
            _LOG.error("MQTT-Verbindung fehlgeschlagen: %s", reason_code)
            return
        _LOG.info("MQTT verbunden")
        client.publish(BRIDGE_AVAIL, "online", retain=True)
        client.subscribe(f"{BASE}/+/+/set")
        client.subscribe(f"{BASE}/+/raw/+")
        client.subscribe(f"{DISCOVERY}/status")
        for dev in self.devices.values():
            self._publish_discovery(dev.cfg, dev)

    def publish(self, topic: str, payload, retain: bool = False) -> None:
        self.client.publish(topic, payload, retain=retain)

    # ------------------------------------------------------------ Discovery
    def _publish_discovery(self, d: DeviceConfig, dev: WintectoDevice) -> None:
        uid = d.uid
        t = f"{BASE}/{uid}"
        device = {
            "identifiers": [uid],
            "connections": [["bluetooth", d.mac]],
            "name": d.name,
            "manufacturer": "ABUS",
            "model": "WINTECTO One",
        }
        common = {
            "device": device,
            "availability": [{"topic": BRIDGE_AVAIL}],
            "origin": {"name": "ABUS WINTECTO Bridge", "sw": "0.1.0"},
        }
        proto = dev.protocol
        entities: list[tuple[str, str, dict]] = []

        if proto.supports("open") and proto.supports("close"):
            entities.append(("lock", "lock", {
                "name": "Fensterverriegelung",
                "command_topic": f"{t}/lock/set",
                "state_topic": f"{t}/position",
                "value_template": "{{ 'LOCKED' if value == 'closed' else "
                                  "('UNLOCKED' if value in ['open','tilt'] else 'None') }}",
            }))
        options = [POS_LABELS[a] for a in ("closed", "open", "tilt")
                   if proto.supports({"closed": "close"}.get(a, a))]
        if options:
            entities.append(("select", "position", {
                "name": "Position",
                "icon": "mdi:window-open-variant",
                "options": options,
                "command_topic": f"{t}/position/set",
                "state_topic": f"{t}/position",
                "value_template": "{{ " + json.dumps(POS_LABELS) + ".get(value, 'None') }}",
            }))
        for action, label, icon in (
            ("open", "Öffnen", "mdi:window-open"),
            ("close", "Schließen", "mdi:window-closed"),
            ("tilt", "Kippen", "mdi:window-open-variant"),
            ("status", "Status abfragen", "mdi:refresh"),
        ):
            if action == "status" or proto.supports(action):
                entities.append(("button", f"btn_{action}", {
                    "name": label, "icon": icon,
                    "command_topic": f"{t}/action/set", "payload_press": action,
                }))
        entities.append(("sensor", "battery", {
            "name": "Batterie", "device_class": "battery", "unit_of_measurement": "%",
            "state_class": "measurement", "entity_category": "diagnostic",
            "state_topic": f"{t}/battery",
        }))
        entities.append(("binary_sensor", "ble_connected", {
            "name": "Bluetooth verbunden", "device_class": "connectivity",
            "entity_category": "diagnostic", "state_topic": f"{t}/ble",
        }))
        entities.append(("sensor", "last_error", {
            "name": "Letzter Fehler", "icon": "mdi:alert-circle-outline",
            "entity_category": "diagnostic", "state_topic": f"{t}/error",
        }))

        for component, obj, payload in entities:
            payload.update(common)
            payload["unique_id"] = f"{uid}_{obj}"
            payload["object_id"] = f"{uid}_{obj}"
            self.publish(f"{DISCOVERY}/{component}/{uid}/{obj}/config",
                         json.dumps(payload), retain=True)

    # -------------------------------------------------------------- Status
    def device_update(self, uid: str, update: dict) -> None:
        t = f"{BASE}/{uid}"
        if "position" in update:
            self.publish(f"{t}/position", update["position"], retain=True)
        if "battery" in update:
            self.publish(f"{t}/battery", str(update["battery"]), retain=True)
        if "available" in update:
            self.publish(f"{t}/ble", "ON" if update["available"] else "OFF", retain=True)
        if "error" in update:
            self.publish(f"{t}/error", update["error"][:250], retain=True)

    # ------------------------------------------------------------- Befehle
    def _on_message(self, _client, _userdata, msg) -> None:
        payload = msg.payload.decode("utf-8", "replace").strip()
        if msg.topic == f"{DISCOVERY}/status":
            if payload == "online":
                for dev in self.devices.values():
                    self._publish_discovery(dev.cfg, dev)
            return
        parts = msg.topic.split("/")
        if len(parts) != 4:
            return
        _, uid, kind, sub = parts
        dev = self.devices.get(uid)
        if dev is None:
            return
        asyncio.run_coroutine_threadsafe(self._handle(dev, kind, sub, payload), self.loop)

    async def _handle(self, dev: WintectoDevice, kind: str, sub: str, payload: str) -> None:
        uid = dev.cfg.uid
        try:
            if kind == "raw":
                await self._handle_raw(dev, sub, payload)
                return
            if kind == "lock":
                action = {"LOCK": "close", "UNLOCK": "open", "OPEN": "open"}.get(payload)
            elif kind == "position":
                action = {"closed": "close", "open": "open", "tilt": "tilt"}.get(
                    LABEL_POS.get(payload, payload))
            elif kind == "action":
                action = payload
            else:
                return
            if not action:
                _LOG.warning("Unbekannter Befehl %s=%s", kind, payload)
                return
            if action == "status":
                await dev.poll()
            else:
                await dev.run_action(action)
                if not getattr(dev.protocol, "_status_map", None):
                    # kein Rückkanal konfiguriert -> optimistischer Zustand
                    pos = {"close": "closed", "open": "open", "tilt": "tilt"}[action]
                    self.device_update(uid, {"position": pos})
            self.device_update(uid, {"error": "-"})
        except Exception as err:  # noqa: BLE001
            _LOG.error("%s: %s fehlgeschlagen: %s", dev.cfg.name, kind, err)
            self.device_update(uid, {"error": f"{type(err).__name__}: {err}"})

    async def _handle_raw(self, dev: WintectoDevice, sub: str, payload: str) -> None:
        """Debug-Schnittstelle zum Reverse Engineering.

        abus_wintecto/<uid>/raw/write  {"char": "<uuid>", "hex": "aa01..", "response": true}
        abus_wintecto/<uid>/raw/read   <uuid>
        Ergebnisse: raw/read_result, raw/notify
        """
        t = f"{BASE}/{dev.cfg.uid}/raw"
        if sub == "write":
            req = json.loads(payload)
            for frame in parse_hex_frames(req["hex"]):
                await dev.write_raw(req["char"], frame, bool(req.get("response", True)))
        elif sub == "read":
            data = await dev.read_raw(payload)
            self.publish(f"{t}/read_result", json.dumps({"char": payload, "hex": data.hex()}))
