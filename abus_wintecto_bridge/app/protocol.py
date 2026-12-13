"""Protokoll-Schicht.

Das BLE-Protokoll des ABUS WINTECTO One ist nicht öffentlich dokumentiert
(laut ABUS AES-128-verschlüsselt, gerätespezifischer Schlüssel). Diese Datei
ist die Stelle, an der das Protokoll implementiert wird.

`RawHexProtocol` sendet konfigurierbare Hex-Frames und wertet Notifications
über eine Präfix-Tabelle aus. Das funktioniert nur, wenn das Gerät keine
Challenge/Response (wechselnde Nonce) verlangt. Ist das der Fall, muss hier
eine eigene Klasse mit Handshake und Verschlüsselung entstehen
(siehe `Protocol`-Schnittstelle).
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod

from config import DeviceConfig, parse_hex_frames

_LOG = logging.getLogger(__name__)

POSITIONS = ("closed", "open", "tilt")


class Protocol(ABC):
    """Schnittstelle zwischen BLE-Transport und Home Assistant."""

    write_char: str | None
    notify_char: str | None

    async def handshake(self, write) -> None:  # noqa: B027 - optional
        """Optionale Authentifizierung nach dem Verbinden."""

    @abstractmethod
    def command(self, action: str) -> list[bytes]:
        """Frames für eine Aktion (open/close/tilt/status/battery)."""

    @abstractmethod
    def parse(self, data: bytes) -> dict:
        """Notification -> {'position': ..., 'battery': ...} (Teilmengen erlaubt)."""

    def supports(self, action: str) -> bool:
        return bool(self.command(action))


class RawHexProtocol(Protocol):
    def __init__(self, dev: DeviceConfig) -> None:
        self.write_char = dev.write_char
        self.notify_char = dev.notify_char
        self._cmds = {
            "open": parse_hex_frames(dev.cmd_open),
            "close": parse_hex_frames(dev.cmd_close),
            "tilt": parse_hex_frames(dev.cmd_tilt),
            "status": parse_hex_frames(dev.cmd_status),
            "battery": parse_hex_frames(dev.cmd_battery),
        }
        # Format: "0a01=closed, 0a02=open, 0a03=tilt"
        self._status_map: list[tuple[bytes, str]] = []
        for item in (dev.status_map or "").split(","):
            if "=" not in item:
                continue
            prefix, state = (s.strip() for s in item.split("=", 1))
            if state not in POSITIONS:
                _LOG.warning("status_map: unbekannter Zustand '%s' ignoriert", state)
                continue
            self._status_map.append((bytes.fromhex(prefix.replace(" ", "")), state))
        # längste Präfixe zuerst prüfen
        self._status_map.sort(key=lambda t: len(t[0]), reverse=True)

    def command(self, action: str) -> list[bytes]:
        return self._cmds.get(action, [])

    def parse(self, data: bytes) -> dict:
        for prefix, state in self._status_map:
            if data.startswith(prefix):
                return {"position": state}
        return {}
