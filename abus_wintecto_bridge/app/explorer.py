"""Explorer-Modus: findet ABUS-Geräte und dokumentiert deren GATT-Struktur.

Ergebnisse landen im Log und als JSON unter /share/abus_wintecto/.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

from config import Config

_LOG = logging.getLogger(__name__)
OUT_DIR = "/share/abus_wintecto"
NOTIFY_LISTEN_S = 30


async def scan(cfg: Config) -> list[str]:
    _LOG.info("Scanne %ss nach BLE-Geräten (Filter: '%s') ...", cfg.scan_seconds, cfg.name_filter)
    found = await BleakScanner.discover(timeout=cfg.scan_seconds, return_adv=True)
    flt = cfg.name_filter.lower()
    hits: list[str] = []
    for addr, (dev, adv) in sorted(found.items(), key=lambda i: -i[1][1].rssi):
        name = adv.local_name or dev.name or ""
        if flt and flt not in name.lower():
            continue
        hits.append(addr)
        _LOG.info(
            "GEFUNDEN %s  name=%r  rssi=%s\n    services=%s\n    manufacturer=%s\n    service_data=%s",
            addr, name, adv.rssi, adv.service_uuids,
            {hex(k): v.hex() for k, v in adv.manufacturer_data.items()},
            {k: v.hex() for k, v in adv.service_data.items()},
        )
    if not hits:
        _LOG.warning("Keine passenden Geräte gefunden. Ist der Antrieb wach / in Reichweite? "
                     "Ggf. name_filter leeren, um alle Geräte zu sehen.")
    return hits


async def dump_gatt(address: str) -> None:
    report: dict = {"address": address, "time": datetime.now().isoformat(), "services": []}
    _LOG.info("Verbinde mit %s für GATT-Dump ...", address)
    try:
        async with BleakClient(address, timeout=25) as client:
            for svc in client.services:
                s = {"uuid": svc.uuid, "description": svc.description, "characteristics": []}
                _LOG.info("[Service] %s  (%s)", svc.uuid, svc.description)
                for ch in svc.characteristics:
                    c = {"uuid": ch.uuid, "handle": ch.handle,
                         "properties": ch.properties, "description": ch.description}
                    if "read" in ch.properties:
                        try:
                            c["value"] = bytes(await client.read_gatt_char(ch)).hex()
                        except BleakError as err:
                            c["read_error"] = str(err)
                    _LOG.info("   [Char] %s  %s  value=%s", ch.uuid, ",".join(ch.properties),
                              c.get("value", c.get("read_error", "-")))
                    s["characteristics"].append(c)
                report["services"].append(s)

            notes: list[dict] = []

            def mk(uuid):
                def h(_c, data):
                    _LOG.info("   [Notify] %s -> %s", uuid, bytes(data).hex())
                    notes.append({"char": uuid, "hex": bytes(data).hex()})
                return h

            for svc in client.services:
                for ch in svc.characteristics:
                    if {"notify", "indicate"} & set(ch.properties):
                        try:
                            await client.start_notify(ch, mk(ch.uuid))
                        except BleakError as err:
                            _LOG.info("   notify %s nicht möglich: %s", ch.uuid, err)
            _LOG.info("Höre %ss auf Notifications (jetzt ggf. Antrieb am Griff bedienen) ...",
                      NOTIFY_LISTEN_S)
            await asyncio.sleep(NOTIFY_LISTEN_S)
            report["notifications"] = notes
    except (BleakError, asyncio.TimeoutError) as err:
        _LOG.error("GATT-Dump von %s fehlgeschlagen: %s", address, err)
        report["error"] = str(err)

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, f"gatt_{address.replace(':', '')}.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    _LOG.info("Report gespeichert: %s", path)


async def run(cfg: Config) -> None:
    hits = await scan(cfg)
    targets = [d.mac for d in cfg.devices] or hits
    for addr in targets:
        await dump_gatt(addr)
