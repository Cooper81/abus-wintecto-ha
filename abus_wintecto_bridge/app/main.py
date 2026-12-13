"""Einstiegspunkt der ABUS WINTECTO One Bridge."""
from __future__ import annotations

import asyncio
import logging
import signal

import explorer
from ble_device import WintectoDevice
from config import load
from mqtt_bridge import MqttBridge
from protocol import RawHexProtocol

_LOG = logging.getLogger("wintecto")


async def poll_loop(bridge: MqttBridge, dev: WintectoDevice, interval: int) -> None:
    while True:
        try:
            await dev.poll()
        except Exception as err:  # noqa: BLE001
            _LOG.warning("%s: Abfrage fehlgeschlagen: %s", dev.cfg.name, err)
            bridge.device_update(dev.cfg.uid, {"available": False,
                                               "error": f"{type(err).__name__}: {err}"})
        await asyncio.sleep(interval)


async def main() -> None:
    cfg = load()
    logging.basicConfig(level=cfg.log_level.upper(),
                        format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    logging.getLogger("bleak").setLevel(logging.WARNING)

    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    if cfg.mode == "explore":
        await explorer.run(cfg)
        _LOG.info("Explorer fertig. RAW-Topics bleiben für konfigurierte Geräte aktiv.")

    bridge = MqttBridge(cfg, loop)
    tasks: list[asyncio.Task] = []
    for dcfg in cfg.devices:
        dev = WintectoDevice(
            dcfg, RawHexProtocol(dcfg),
            on_update=lambda u, uid=dcfg.uid: bridge.device_update(uid, u),
            keep_connected=cfg.keep_connected,
        )
        bridge.add_device(dev)
        if cfg.mode == "bridge" and cfg.poll_interval > 0:
            tasks.append(asyncio.create_task(poll_loop(bridge, dev, cfg.poll_interval)))
    if not cfg.devices:
        _LOG.warning("Keine Geräte konfiguriert – trage MAC-Adressen unter 'devices' ein.")
    bridge.start()

    await stop.wait()
    _LOG.info("Beende ...")
    for t in tasks:
        t.cancel()
    for dev in bridge.devices.values():
        await dev.close()
    bridge.stop()


if __name__ == "__main__":
    asyncio.run(main())
