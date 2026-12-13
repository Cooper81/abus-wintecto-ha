# ABUS WINTECTO One Bridge

Diese App verbindet einen oder mehrere **ABUS WINTECTO One** Fensterantriebe über das
Bluetooth des Raspberry Pi mit Home Assistant. Die Geräte erscheinen per **MQTT-Discovery**
automatisch als Gerät mit diesen Entitäten:

| Entität | Typ | Funktion |
|---|---|---|
| Fensterverriegelung | `lock` | Verriegeln = Schließen, Entriegeln = Öffnen |
| Position | `select` | Geschlossen / Offen / Gekippt |
| Öffnen, Schließen, Kippen, Status abfragen | `button` | Einzelaktionen |
| Batterie | `sensor` | Über den Standard-BLE-Battery-Service, falls das Gerät ihn anbietet |
| Bluetooth verbunden, Letzter Fehler | Diagnose | Fehlersuche |

## Voraussetzungen

* Home Assistant OS auf dem Raspberry Pi (eingebautes Bluetooth oder USB-Dongle)
* **Mosquitto broker** App und die **MQTT-Integration** sind eingerichtet
* Antrieb in Reichweite des Pi (BLE: realistisch 5–10 m durch Wände)

## ⚠️ Wichtig: Das Protokoll ist nicht öffentlich

ABUS dokumentiert das Bluetooth-Protokoll nicht. Laut ABUS ist die Kommunikation
**AES-128-verschlüsselt** und an die Keycard des Geräts gebunden. Diese App bringt deshalb
alles für die Brücke mit (BLE-Verbindung, Wiederverbinden, MQTT, Entitäten). Die Befehle
selbst musst du aber an deinem Gerät ermitteln. Dafür gibt es zwei Werkzeuge:

1. den **Explorer-Modus**
2. die **RAW-MQTT-Schnittstelle**

Bei Erfolg bleibt der Zustand nicht dauerhaft so: Ein Firmware-Update von ABUS kann das
Verhalten jederzeit ändern.

## Schritt 1 – Explorer-Modus

1. `mode: explore` setzen und die App starten.
2. Den Antrieb aufwecken, also kurz am Griff bedienen oder die ABUS-One-App öffnen und wieder schließen.
3. Im Log erscheinen alle Geräte, deren Name `name_filter` enthält, mit MAC-Adresse,
   Advertising-Daten und vollständiger GATT-Struktur (Services, Characteristics, Notifications).
4. Der Report liegt zusätzlich unter `/share/abus_wintecto/gatt_<MAC>.json`.

> Die ABUS-One-App auf dem Handy muss währenddessen **getrennt** sein: Der Antrieb nimmt
> meist nur eine Verbindung gleichzeitig an.

## Schritt 2 – Befehle mitschneiden

1. Android: In den Entwickleroptionen **„Bluetooth-HCI-Snoop-Log aktivieren"** einschalten
   und Bluetooth einmal aus- und wieder einschalten.
2. In der ABUS-One-App mehrmals öffnen, kippen und schließen. Notiere die Uhrzeiten.
3. Einen Fehlerbericht ziehen (`adb bugreport`) und die `btsnoop_hci.log` in **Wireshark**
   öffnen. Filter: `btatt && bluetooth.addr == <MAC>`.
4. Zu jeder Aktion die *Write Requests* notieren: Characteristic-UUID und Hex-Wert.

**Prüfung auf Replay-Fähigkeit:** Führe dieselbe Aktion zweimal aus und vergleiche die Bytes.

* **Identisch** → Die Befehle lassen sich direkt in die Konfiguration eintragen (Schritt 3).
* **Jedes Mal anders**, und vorher liest die App einen Zufallswert (Challenge) → Das Gerät
  nutzt Challenge/Response. Dann musst du in `app/protocol.py` eine eigene `Protocol`-Klasse
  mit `handshake()` und Verschlüsselung schreiben. Den Schlüssel dafür gibt die App nicht
  ohne Weiteres heraus.

## Schritt 3 – Testen per MQTT (z. B. Einstellungen → MQTT → „Paket veröffentlichen")

```
Topic:   abus_wintecto/wintecto_aabbccddeeff/raw/write
Payload: {"char": "0000fff1-0000-1000-8000-00805f9b34fb", "hex": "aa0102"}
```

Antworten des Geräts erscheinen auf `abus_wintecto/<id>/raw/notify`. Lesen geht über
`.../raw/read` mit der UUID als Payload; das Ergebnis kommt auf `.../raw/read_result`.

## Schritt 4 – Konfiguration für den Betrieb

```yaml
mode: bridge
poll_interval: 300
keep_connected: false
devices:
  - name: Fenster Schlafzimmer
    mac: "AA:BB:CC:DD:EE:FF"
    write_char: "0000fff1-0000-1000-8000-00805f9b34fb"   # aus Explorer/Mitschnitt
    notify_char: "0000fff2-0000-1000-8000-00805f9b34fb"
    cmd_open:  "aa0102"
    cmd_close: "aa0103"
    cmd_tilt:  "aa0104"
    cmd_status: "aa0201"
    status_map: "bb01=closed, bb02=open, bb03=tilt"
```

* Mehrere Frames pro Aktion trennst du mit `;`, z. B. `"aa01; aa02"`.
* `status_map` ordnet Notification-Anfänge (Hex-Präfix) einer Position zu.
  Ohne `status_map` setzt die App die Position nach einem Befehl optimistisch.
* Die UUIDs und Hex-Werte oben sind **Platzhalter**, nicht die echten ABUS-Werte.

## Installation

1. Repository auf GitHub hochladen und in `repository.yaml` und `config.yaml` die URL eintragen.
2. In Home Assistant **Einstellungen → Apps → App-Store → ⋮ → Repositories** die URL hinzufügen.
   Alternativ den Ordner `abus_wintecto_bridge` per Samba/SSH nach `/addons/` kopieren;
   dann erscheint er unter „Lokale Apps".
3. Die App installieren, konfigurieren und starten.

## Hinweise

* Die Bluetooth-Integration von HA und diese App teilen sich den Adapter über BlueZ.
  Das funktioniert in der Regel. Bei Verbindungsproblemen hilft ein zweiter USB-BT-Dongle.
* Für Fenster mit Einbruchschutz gilt: Eine fehlerhafte Automation kann das Fenster öffnen.
  Automationen mit Bedacht bauen.
