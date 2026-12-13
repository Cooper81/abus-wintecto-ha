"""BLE-Transport für ein WINTECTO-One-Gerät (bleak über BlueZ/D-Bus)."""
from __future__ import annotations

import asyncio
import logging
from typing import Callable

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

from config import DeviceConfig
from protocol import Protocol

_LOG = logging.getLogger(__name__)

BATTERY_LEVEL_CHAR = "00002a19-0000-1000-8000-00805f9b34fb"
IDLE_DISCONNECT_S = 15


class WintectoDevice:
    def __init__(
        self,
        cfg: DeviceConfig,
        protocol: Protocol,
        on_update: Callable[[dict], None],
        keep_connected: bool,
    ) -> None:
        self.cfg = cfg
        self.protocol = protocol
        self._on_update = on_update
        self._keep = keep_connected
        self._client: BleakClient | None = None
        self._lock = asyncio.Lock()
        self._idle_task: asyncio.Task | None = None
        self._subscribed: list[str] = []
        self.raw_listener: Callable[[str, bytes], None] | None = None

    # ------------------------------------------------------------ Verbindung
    @property
    def connected(self) -> bool:
        return bool(self._client and self._client.is_connected)

    def _disconnected(self, _client: BleakClient) -> None:
        _LOG.info("%s: Verbindung getrennt", self.cfg.name)
        self._on_update({"available": False})

    async def _ensure_connected(self) -> BleakClient:
        if self.connected:
            return self._client  # type: ignore[return-value]
        _LOG.info("%s: suche %s ...", self.cfg.name, self.cfg.mac)
        ble_dev = await BleakScanner.find_device_by_address(self.cfg.mac, timeout=20)
        if ble_dev is None:
            raise BleakError(f"{self.cfg.mac} nicht gefunden (außer Reichweite?)")
        client = BleakClient(ble_dev, disconnected_callback=self._disconnected, timeout=20)
        await client.connect()
        self._client = client
        _LOG.info("%s: verbunden", self.cfg.name)

        self._subscribed = []
        notify_uuids = [self.protocol.notify_char] if self.protocol.notify_char else []
        if not notify_uuids:
            # ohne Vorgabe: alle notify/indicate-Characteristics abonnieren
            for svc in client.services:
                for ch in svc.characteristics:
                    if {"notify", "indicate"} & set(ch.properties):
                        notify_uuids.append(ch.uuid)
        for uuid in notify_uuids:
            try:
                await client.start_notify(uuid, self._make_handler(uuid))
                self._subscribed.append(uuid)
            except BleakError as err:
                _LOG.debug("start_notify %s fehlgeschlagen: %s", uuid, err)

        await self.protocol.handshake(self._write)
        self._on_update({"available": True})
        return client

    def _make_handler(self, uuid: str):
        def handler(_char, data: bytearray) -> None:
            data = bytes(data)
            _LOG.debug("%s: notify %s -> %s", self.cfg.name, uuid, data.hex())
            if self.raw_listener:
                self.raw_listener(uuid, data)
            parsed = self.protocol.parse(data)
            if parsed:
                self._on_update(parsed)

        return handler

    def _schedule_idle_disconnect(self) -> None:
        if self._keep:
            return
        if self._idle_task:
            self._idle_task.cancel()
        self._idle_task = asyncio.create_task(self._idle_disconnect())

    async def _idle_disconnect(self) -> None:
        await asyncio.sleep(IDLE_DISCONNECT_S)
        async with self._lock:
            if self.connected:
                await self._client.disconnect()  # type: ignore[union-attr]

    async def close(self) -> None:
        if self.connected:
            await self._client.disconnect()  # type: ignore[union-attr]

    # ------------------------------------------------------------- Aktionen
    async def _write(self, data: bytes, char: str | None = None) -> None:
        char = char or self.protocol.write_char
        if not char:
            raise BleakError("Keine write_char konfiguriert")
        _LOG.debug("%s: write %s <- %s", self.cfg.name, char, data.hex())
        await self._client.write_gatt_char(char, data, response=True)  # type: ignore[union-attr]

    async def run_action(self, action: str) -> None:
        frames = self.protocol.command(action)
        if not frames:
            _LOG.warning("%s: Aktion '%s' ist nicht konfiguriert", self.cfg.name, action)
            return
        async with self._lock:
            await self._ensure_connected()
            for frame in frames:
                await self._write(frame)
                await asyncio.sleep(0.2)
        self._schedule_idle_disconnect()

    async def write_raw(self, char: str, data: bytes, response: bool = True) -> None:
        async with self._lock:
            client = await self._ensure_connected()
            _LOG.info("%s: RAW write %s <- %s", self.cfg.name, char, data.hex())
            await client.write_gatt_char(char, data, response=response)
        self._schedule_idle_disconnect()

    async def read_raw(self, char: str) -> bytes:
        async with self._lock:
            client = await self._ensure_connected()
            data = bytes(await client.read_gatt_char(char))
        self._schedule_idle_disconnect()
        return data

    async def poll(self) -> None:
        """Status abfragen + Batterie (Standard-Battery-Service, falls vorhanden)."""
        async with self._lock:
            client = await self._ensure_connected()
            for frame in self.protocol.command("status"):
                await self._write(frame)
            for frame in self.protocol.command("battery"):
                await self._write(frame)
            if client.services.get_characteristic(BATTERY_LEVEL_CHAR):
                try:
                    level = (await client.read_gatt_char(BATTERY_LEVEL_CHAR))[0]
                    self._on_update({"battery": int(level)})
                except BleakError as err:
                    _LOG.debug("Batterie lesen fehlgeschlagen: %s", err)
            await asyncio.sleep(1.0)  # Zeit für Notifications
        self._schedule_idle_disconnect()
