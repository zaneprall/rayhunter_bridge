# Rayhunter for Home Assistant

<p align="center">
  Home Assistant integration for the <a href="https://github.com/EFForg/rayhunter">Electronic Frontier Foundation Rayhunter</a> running on an Orbic RC400L.
</p>

<p align="center">
  USB/ADB connection · Native Home Assistant entities · No MQTT required
</p>


## Overview

**Rayhunter for Home Assistant** connects an EFF Rayhunter device directly to Home Assistant OS to monitor potentially suspicious cellular-network behavior.

The project consists of two pieces:

- **Rayhunter Bridge** — a Home Assistant app that manages USB access, ADB, port forwarding, and communication with Rayhunter.
- **Rayhunter Integration** — a native Home Assistant custom integration that turns Rayhunter state into devices, sensors, and binary sensors.

The bridge communicates directly with Rayhunter's HTTP API. MQTT, Mosquitto, and external message brokers are not required.


![Rayhunter device overview](Deviceinfo.png)


### Architecture

```text
┌─────────────────────┐
│    Orbic RC400L     │
│   EFF Rayhunter     │
└──────────┬──────────┘
           │
           │ USB / ADB
           ▼
┌─────────────────────┐
│  Rayhunter Bridge   │
│ Home Assistant App  │
└──────────┬──────────┘
           │
           │ Internal HTTP API
           ▼
┌─────────────────────┐
│     Rayhunter       │
│  HA Integration     │
└──────────┬──────────┘
           │
           ▼
┌─────────────────────┐
│ Home Assistant      │
│ Device & Entities   │
└─────────────────────┘
           │
           ▼
┌─────────────────────┐
│ Your automation     │
│                     │
└─────────────────────┘
```

---

![Rayhunter entity](tool.png)
## Features

- Direct USB connection between Home Assistant OS and the Orbic RC400L
- Automatic ADB device detection
- Persistent ADB port forwarding to the Rayhunter API
- Native Home Assistant device and entity model
- Live Rayhunter warning state
- Warning severity tracking
- Recording state and metadata
- Battery and charging status
- Storage statistics
- Storage low alert, including when Rayhunter stops recording because the Orbic is full
- Button to delete old recordings
- Optional automatic cleanup of old recordings
- Memory statistics
- Rayhunter runtime information
- Home Assistant Supervisor discovery
- Automatic unavailable state if communication fails
- No MQTT dependency
- No cloud dependency

---

## Home Assistant Entities

### Primary

| Entity | Description |
|---|---|
| **Active warning** | Indicates whether Rayhunter has detected a Low, Medium, or High severity event |
| **Warning severity** | Highest warning severity observed during the current recording |
| **Recording** | Indicates whether Rayhunter is currently recording |
| **Charging** | Whether the Orbic is charging. The Orbic stops charging once its battery is full, so this shows Not charging at 100% even while it is plugged in. |
| **Storage low** | On when the Orbic has less than 10 MB free, or when Rayhunter stopped recording because the disk filled up |

### Controls

| Entity | Description |
|---|---|
| **Delete old recordings** | Deletes finished recordings older than 14 days (configurable). See [Storage](#storage). |

### Diagnostics

The integration also exposes:

- Battery level
- Bridge version and bridge data
- Current recording
- Current recording start time
- Current recording size
- Current recording last-message time
- Current recording GPS mode
- Current recording compression state
- Completed recording count
- Total recording count
- Warning count
- Last warning
- Last warning time
- Disk total
- Disk used
- Disk free
- Disk usage percentage
- Memory total
- Memory used
- Memory free

Storage and memory values use Home Assistant-native KiB/MiB units.

---

## Warning Behavior

Rayhunter reports four event severities:

```text
Informational
Low
Medium
High
```

For Home Assistant:

- **Informational** does not activate the warning sensor.
- **Low**, **Medium**, and **High** activate `Active warning`.
- `Warning severity` reflects the highest warning observed during the current recording.
- Starting a new recording resets the current warning state.

If communication with Rayhunter is lost, the integration becomes **Unavailable** instead of incorrectly reporting a safe state.

---

## Storage

The Orbic has about 215 MB for recordings, and Rayhunter does not delete old recordings on its own. When less than 1 MB is free, Rayhunter stops recording and does not start again by itself. Nothing is monitored until a new recording is started.

**Storage low** turns on when less than 10 MB is free, or when Rayhunter has stopped recording because the disk filled up. Use it in an automation to get notified.

**Delete old recordings** deletes finished recordings that last received data more than `delete_older_than_days` days ago (14 by default). Age is measured on the Orbic's own clock, so a wrong clock on the Orbic does not make every recording look old. A notification shows what was deleted and how much space was freed.

**Automatic cleanup** is off by default. When it is on and less than `auto_cleanup_free_mb` is free (20 MB by default), the app deletes the oldest finished recordings, one per minute, until enough space is free. If Rayhunter had stopped recording because the disk was full, the app starts a new recording once there is space again.

Neither the button nor automatic cleanup deletes:

- the recording in progress
- recordings that contain a Low, Medium, or High warning
- recordings whose analysis report cannot be read

If only those recordings are left, Storage low stays on until you download and delete them from the Rayhunter web interface.

These are set in the app's Configuration tab:

| Option | Default | Description |
|---|---:|---|
| `delete_older_than_days` | `14` | Age used by the Delete old recordings button |
| `auto_cleanup` | `false` | Turn automatic cleanup on |
| `auto_cleanup_free_mb` | `20` | Automatic cleanup starts when less than this much space is free |

---

## Requirements

This project is currently designed and tested around:

- Home Assistant OS
- Raspberry Pi 4
- Orbic RC400L
- EFF Rayhunter
- USB connection between the Home Assistant host and Orbic
- ADB enabled on the Orbic

Current tested Rayhunter version:

```text
0.12.0
```

Other Home Assistant OS hardware may work as long as USB passthrough and the required architecture are supported.

The bridge currently supports:

```text
aarch64
amd64
```

---

## Installation

Rayhunter for Home Assistant has two parts, and you need both:

- the **Rayhunter Bridge app**, which connects to the Orbic over USB
- the **Rayhunter integration**, which adds the Rayhunter device and its entities to Home Assistant

Choose one of the two methods below. Method 1 works on any Home Assistant OS system, including Home Assistant Green and Raspberry Pi.

### Before you start

- Rayhunter is installed on the Orbic RC400L, and ADB is enabled and authorized on it.
- The Orbic is connected directly to the Home Assistant host with USB.

### Method 1: Terminal (recommended)

1. In Home Assistant, go to **Settings → Apps → App Store**, install the **Terminal & SSH** app, start it, and select **Open Web UI**. The community **Advanced SSH & Web Terminal** app also works.

2. Paste these commands into the terminal and press Enter:

   ```sh
   APPS=/local_apps; [ -d "$APPS" ] || APPS=/addons
   git clone https://github.com/zaneprall/rayhunter_bridge.git "$APPS/rayhunter-bridge"
   mkdir -p /homeassistant/custom_components
   cp -a "$APPS/rayhunter-bridge/custom_components/rayhunter" /homeassistant/custom_components/
   ha store reload
   ```

   This puts the app in your local apps folder and the integration in your Home Assistant configuration folder. The first line picks the right folder for your terminal app: `/local_apps` in Terminal & SSH, `/addons` in Advanced SSH & Web Terminal.

3. Restart Home Assistant: **Settings → System**, the power button in the top right, then **Restart Home Assistant**.

4. Go to **Settings → Apps → App Store**. **Rayhunter Bridge** is listed under **Local apps**. Install it, then start it.

5. Go to **Settings → Devices & services**. Rayhunter appears under **Discovered**. Select **Add**.

#### Updating

Run these commands in the terminal:

```sh
APPS=/local_apps; [ -d "$APPS" ] || APPS=/addons
git -C "$APPS/rayhunter-bridge" pull
rm -rf /homeassistant/custom_components/rayhunter
cp -a "$APPS/rayhunter-bridge/custom_components/rayhunter" /homeassistant/custom_components/
ha store reload
```

Then open **Rayhunter Bridge** in **Settings → Apps**, select **Update** if it is offered, and restart Home Assistant.

### Method 2: App Store and HACS

Use this method if you already use [HACS](https://hacs.xyz) and prefer not to use a terminal.

Install the app:

1. Go to **Settings → Apps → App Store**, open the menu in the top right, and select **Repositories**.
2. Add `https://github.com/zaneprall/rayhunter_bridge`.
3. Install **Rayhunter Bridge**, then start it.

Install the integration:

1. In HACS, open the menu in the top right and select **Custom repositories**.
2. Add `https://github.com/zaneprall/rayhunter_bridge` with the type **Integration**.
3. Search HACS for **Rayhunter** and select **Download**.
4. Restart Home Assistant.
5. Go to **Settings → Devices & services**. Rayhunter appears under **Discovered**. Select **Add**.

The App Store and HACS show updates for each part. Update both, then restart Home Assistant.

If you use the App Store app but not HACS, install the integration from a terminal instead:

```sh
rm -rf /tmp/rayhunter && mkdir -p /tmp/rayhunter /homeassistant/custom_components
curl -fsSL https://github.com/zaneprall/rayhunter_bridge/archive/refs/heads/main.tar.gz | tar -xz -C /tmp/rayhunter
rm -rf /homeassistant/custom_components/rayhunter
cp -a /tmp/rayhunter/*/custom_components/rayhunter /homeassistant/custom_components/
rm -rf /tmp/rayhunter
```

Then restart Home Assistant. Run the same commands again to update.

Do not install the app with both methods. Only one copy of the app can use the Orbic's USB connection.

### If Rayhunter is not discovered

Go to **Settings → Devices & services → Add integration**, choose **Rayhunter**, and enter the bridge URL:

- Method 1: `http://local-rayhunter-bridge:8099` (filled in for you)
- Method 2: the URL in the app's **Log** tab, on the line that starts with `Published Rayhunter discovery information:`

### Testing a development branch

Testers using Method 1 can switch to a branch with:

```sh
APPS=/local_apps; [ -d "$APPS" ] || APPS=/addons
cd "$APPS/rayhunter-bridge"
git fetch
git checkout BRANCH_NAME
git pull
rm -rf /homeassistant/custom_components/rayhunter
cp -a custom_components/rayhunter /homeassistant/custom_components/
ha store reload
```

Then update **Rayhunter Bridge** from its app page and restart Home Assistant. To go back, run the same commands with `main` as the branch name.

---
## API Examples

The Rayhunter Bridge exposes a small HTTP API on port `8099`. It is read-only apart from `POST /api/recordings/delete-old`, which only Home Assistant may call.

The examples below use the internal hostname for a local app installation, `local-rayhunter-bridge`. For an App Store repository installation, use the bridge hostname discovered by Home Assistant. Run these commands from an environment that can reach the app's internal network.

### Health check

GET `/healthz`

Returns 200 while the bridge is running, even if the Orbic is not reachable yet. Use `/api/status` to check Rayhunter itself.

Example:
```sh
curl http://local-rayhunter-bridge:8099/healthz
```
Example response:

```json
{"ok":true,"api_version":1,"bridge_version":"1.2.0"}
```


### Current status

GET `/api/status`

Example:
```sh
curl http://local-rayhunter-bridge:8099/api/status
```
Pretty-printed with jq:
```sh
curl -s http://local-rayhunter-bridge:8099/api/status | jq
```
This endpoint returns the bounded state used by Home Assistant, including:

- device availability
- recording state
- warning state and severity
- battery state
- disk and memory statistics
- Rayhunter runtime information
- current recording metadata

Example response:
```json
{
  "api_version": 1,
  "bridge_version": "1.2.0",
  "device_id": "rayhunter_orbic",
  "device_name": "Rayhunter (Orbic)",
  "available": true,
  "recording": true,
  "current_recording": "1786861508",
  "completed_recording_count": 5,
  "total_recording_count": 6,
  "active_warning": false,
  "severity": "clear",
  "warning_count": 0,
  "last_warning": null,
  "last_warning_time": null,
  "report_version": 2,
  "battery_level": 100,
  "plugged_in": true,
  "rayhunter_version": "0.12.0",
  "system_os": "Linux 3.18.48",
  "arch": "armv7l",
  "disk_stats": {
    "partition": "/data/rayhunter/qmdl",
    "total_size": "214.7M",
    "used_size": "10.2M",
    "available_size": "204.5M",
    "used_percent": "4%",
    "mounted_on": "/data/rayhunter/qmdl",
    "available_bytes": 214437888
  },
  "memory_stats": {
    "total": "159.9M",
    "used": "137.3M",
    "free": "22.6M"
  },
  "runtime_metadata": {
    "rayhunter_version": "0.12.0",
    "system_os": "Linux 3.18.48",
    "arch": "armv7l"
  },
  "battery_status": {
    "level": 100,
    "is_plugged_in": true
  },
  "current_entry": {
    "name": "1786861508",
    "start_time": "2026-08-16T02:25:08.001508736-04:00",
    "last_message_time": "2026-08-16T05:27:26.336820189-04:00",
    "qmdl_size_bytes": 456039,
    "rayhunter_version": "0.12.0",
    "system_os": "Linux 3.18.48",
    "arch": "armv7l",
    "stop_reason": null,
    "upload_time": null,
    "gps_mode": 0,
    "compressed": true
  },
  "latest_completed_entry": {
    "name": "1786861493",
    "start_time": "2026-08-16T02:24:53.811125408-04:00",
    "last_message_time": "2026-08-16T02:25:07.457202851-04:00",
    "qmdl_size_bytes": 630,
    "rayhunter_version": "0.12.0",
    "system_os": "Linux 3.18.48",
    "arch": "armv7l",
    "stop_reason": null,
    "upload_time": null,
    "gps_mode": 0,
    "compressed": true
  },
  "storage_cleanup": {
    "delete_older_than_days": 14,
    "auto_cleanup": false,
    "auto_cleanup_free_mb": 20,
    "last_cleanup": null
  },
  "source_endpoints": [
    "/api/system-stats",
    "/api/qmdl-manifest",
    "/api/analysis-report/live"
  ]
}
```

### Raw Rayhunter data

GET `/api/raw`

Example:
```sh
curl -s http://local-rayhunter-bridge:8099/api/raw | jq
```
This endpoint returns the full upstream responses from:

- `/api/system-stats`
- `/api/qmdl-manifest`

Unlike `/api/status`, this data is not bounded and may grow as additional recordings accumulate.

### Delete old recordings

POST `/api/recordings/delete-old`

Used by the **Delete old recordings** button. The bridge only accepts this request from Home Assistant; other apps get `403`. See [Storage](#storage) for what is deleted.

Example response:

```json
{
  "time": "2026-11-28T20:00:00+00:00",
  "trigger": "button",
  "older_than_days": 14,
  "deleted": 2,
  "kept_with_warnings": 1,
  "kept_unchecked": 0,
  "free_bytes_before": 1835008,
  "free_bytes_after": 8126464,
  "error": null
}
```


### Check only warning state
```sh
curl -s http://local-rayhunter-bridge:8099/api/status | jq '{
  active_warning,
  severity,
  warning_count,
  last_warning,
  last_warning_time
}'
```

### Check recording state
```sh
curl -s http://local-rayhunter-bridge:8099/api/status | jq '{
  recording,
  current_recording,
  completed_recording_count,
  total_recording_count
}'
```

### Check battery and system health
```sh
curl -s http://local-rayhunter-bridge:8099/api/status | jq '{
  battery_level,
  plugged_in,
  disk_stats,
  memory_stats
}'
```

### Check Rayhunter version
```sh
curl -s http://local-rayhunter-bridge:8099/api/status | jq '{
  rayhunter_version,
  system_os,
  arch
}'
```

## Failure Handling

The bridge intentionally fails closed from Home Assistant's perspective.

If any of the following become unavailable:

- USB device
- ADB
- ADB forwarding
- Rayhunter HTTP API
- Rayhunter Bridge API

the Home Assistant coordinator marks Rayhunter entities as **Unavailable**. Check the logs first. 

---

## Repository Layout

```text
rayhunter_bridge/
├── repository.yaml
├── hacs.json
├── README.md
├── LICENSE
│
├── custom_components/
│   └── rayhunter/
│       ├── __init__.py
│       ├── api.py
│       ├── binary_sensor.py
│       ├── button.py
│       ├── config_flow.py
│       ├── const.py
│       ├── coordinator.py
│       ├── entity.py
│       ├── manifest.json
│       ├── sensor.py
│       └── translations/
│           └── en.json
│
├── Deviceinfo.png
├── tool.png
│
└── rayhunter_bridge/
    ├── config.yaml
    ├── Dockerfile
    ├── README.md
    ├── rayhunter_bridge.py
    ├── run.sh
    └── translations/
        └── en.yaml
```

---

## Versions

| Component | Version |
|---|---:|
| Rayhunter Bridge app | `1.2.0` |
| Bridge API implementation | `1.2.0` |
| Home Assistant integration | `0.4.0` |
| Tested EFF Rayhunter | `0.12.0` |

---

## Development Progress

The core integration is functional and has been tested end-to-end with a physical Orbic RC400L running Rayhunter.

Current functionality includes:

- USB detection
- ADB connection
- automatic ADB forwarding
- Rayhunter API access
- Home Assistant polling
- recording state
- device diagnostics
- live warning detection
- severity reporting
- warning-state reset after starting a new recording
- recovery after reconnecting the Orbic


If you are in Europe, the Middle East, or Africa and want to help test or donate a TP-Link M7350 for development, please [open an issue](https://github.com/zaneprall/rayhunter_bridge/issues).

## Rayhunter

[Rayhunter](https://github.com/EFForg/rayhunter) is an open-source project from the Electronic Frontier Foundation for detecting potentially suspicious cellular-network behavior.

This Home Assistant project is independent and is **not maintained or endorsed by the Electronic Frontier Foundation**.

---

## License

See [LICENSE](LICENSE).
