"""Liest die Add-on-Optionen (/data/options.json) und die MQTT-Umgebung."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

OPTIONS_PATH = os.environ.get("OPTIONS_PATH", "/data/options.json")


@dataclass
class DeviceConfig:
    name: str
    mac: str
    write_char: str | None = None
    notify_char: str | None = None
    cmd_open: str | None = None
    cmd_close: str | None = None
    cmd_tilt: str | None = None
    cmd_status: str | None = None
    cmd_battery: str | None = None
    status_map: str | None = None

    @property
    def uid(self) -> str:
        return "wintecto_" + self.mac.replace(":", "").lower()


@dataclass
class Config:
    mode: str = "explore"
    log_level: str = "info"
    scan_seconds: int = 20
    name_filter: str = "ABUS"
    poll_interval: int = 60
    keep_connected: bool = False
    devices: list[DeviceConfig] = field(default_factory=list)
    mqtt_host: str = "core-mosquitto"
    mqtt_port: int = 1883
    mqtt_user: str | None = None
    mqtt_pass: str | None = None


def _clean(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def load() -> Config:
    with open(OPTIONS_PATH, encoding="utf-8") as fh:
        raw = json.load(fh)
    devices = [
        DeviceConfig(**{k: _clean(v) for k, v in d.items()})
        for d in raw.pop("devices", [])
    ]
    for d in devices:
        d.mac = d.mac.upper()
    cfg = Config(devices=devices, **raw)
    cfg.mqtt_host = os.environ.get("MQTT_HOST") or cfg.mqtt_host
    cfg.mqtt_port = int(os.environ.get("MQTT_PORT") or cfg.mqtt_port)
    cfg.mqtt_user = os.environ.get("MQTT_USER") or None
    cfg.mqtt_pass = os.environ.get("MQTT_PASS") or None
    return cfg


def parse_hex_frames(value: str | None) -> list[bytes]:
    """'AA01FF; AA02' -> [b'\\xaa\\x01\\xff', b'\\xaa\\x02'] (mehrere Frames mit ';')."""
    if not value:
        return []
    frames = []
    for part in value.split(";"):
        part = re.sub(r"[\s:\-]", "", part)
        if part.lower().startswith("0x"):
            part = part[2:]
        if part:
            frames.append(bytes.fromhex(part))
    return frames
