# Rayhunter for Home Assistant

Get [EFF Rayhunter](https://github.com/EFForg/rayhunter) alerts from an Orbic RC400L in Home Assistant. The Orbic plugs into your Home Assistant host over USB. No MQTT or cloud service needed.

This project is independent and is **not maintained or endorsed by the Electronic Frontier Foundation**.

![Rayhunter device in Home Assistant](Deviceinfo.png)

## How it works

There are two parts, and you need both:

- **Rayhunter Bridge** is a Home Assistant app. It connects to the Orbic over USB and ADB and serves Rayhunter's state on Home Assistant's internal network.
- **Rayhunter** is a custom integration. It polls the bridge every 3 seconds and creates the device and its entities.

## Requirements

- Home Assistant OS on aarch64 or amd64. Tested on Raspberry Pi 4 and Home Assistant Green.
- An Orbic RC400L running Rayhunter (tested with 0.12.0), with ADB enabled and authorized.
- The Orbic plugged directly into the Home Assistant host with USB.

## Installation

### With the terminal (recommended)

1. Install and open the **Terminal & SSH** app from **Settings → Apps → App Store**.
2. Run:

   ```sh
   APPS=/local_apps; [ -d "$APPS" ] || APPS=/addons
   git clone https://github.com/zaneprall/rayhunter_bridge.git "$APPS/rayhunter-bridge"
   mkdir -p /homeassistant/custom_components
   cp -a "$APPS/rayhunter-bridge/custom_components/rayhunter" /homeassistant/custom_components/
   ha store reload
   ```

3. Restart Home Assistant.
4. In **Settings → Apps → App Store → Local apps**, install and start **Rayhunter Bridge**.
5. In **Settings → Devices & services**, add the discovered **Rayhunter**.

To update, run the commands below, then update the app from its page and restart Home Assistant. To try a branch, run `git fetch && git checkout BRANCH` after the `cd` line; use `main` to go back.

```sh
APPS=/local_apps; [ -d "$APPS" ] || APPS=/addons
cd "$APPS/rayhunter-bridge"
git pull
rm -rf /homeassistant/custom_components/rayhunter
cp -a custom_components/rayhunter /homeassistant/custom_components/
ha store reload
```

### With the App Store and HACS

1. In **Settings → Apps → App Store**, open the menu, select **Repositories**, and add `https://github.com/zaneprall/rayhunter_bridge`. Install and start **Rayhunter Bridge**.
2. In HACS, open the menu, select **Custom repositories**, and add the same URL with the type **Integration**. Download **Rayhunter**.
3. Restart Home Assistant, then add the discovered **Rayhunter** in **Settings → Devices & services**.

No HACS? Use the terminal method instead. Install the app one way only, because only one copy can use the Orbic's USB connection.

### If Rayhunter is not discovered

Add it from **Settings → Devices & services → Add integration → Rayhunter**. The bridge URL is `http://local-rayhunter-bridge:8099` for the terminal install. For the App Store install, copy it from the app log line that starts with `Published Rayhunter discovery information:`.

## Entities

![Rayhunter entities](tool.png)

| Entity | Meaning |
|---|---|
| **Active warning** | On when Rayhunter has seen a Low, Medium, or High event in the current recording. Informational events don't count. Unknown while nothing is recording, because nothing is being checked. |
| **Warning severity** | Highest severity in the current recording, or `clear`. Unknown while nothing is recording. |
| **Recording** | Whether Rayhunter is recording. |
| **Storage low** | On below 10 MB free, or when Rayhunter stopped recording because the disk filled up. |
| **Charging** | Whether the Orbic is charging. It stops charging at a full battery, so a plugged-in Orbic at 100% shows Not charging. |
| **Start recording** | Button. Starts a recording when Rayhunter isn't recording. |
| **Delete old recordings** | Button. See [Storage](#storage). |

Diagnostic entities cover the battery, the current recording, warning details, recording counts, disk, and memory.

Warnings reset when a new recording starts. If the bridge or the Orbic can't be reached, the entities become unavailable instead of showing a safe state.

## Storage

The Orbic has about 215 MB for recordings, and Rayhunter never deletes them. Below 1 MB free it stops recording and does not start again, so nothing is being monitored.

- **Delete old recordings** deletes finished recordings older than 14 days.
- **Automatic cleanup** is off by default. When on, it deletes the oldest finished recordings, one a minute, while less than 20 MB is free. If Rayhunter stopped because the disk was full, it starts recording again.
- Neither one deletes the recording in progress, recordings with warnings, or recordings whose analysis can't be read. Download anything you want to keep from Rayhunter's web page first.

Set these in the app's **Configuration** tab: `delete_older_than_days` (default 14), `auto_cleanup` (default off), and `auto_cleanup_free_mb` (default 20).

## Bridge API

The app serves a small API on port 8099 inside Home Assistant's internal network. From the Terminal & SSH app:

```sh
curl -s http://local-rayhunter-bridge:8099/api/status | jq
```

| Endpoint | Returns |
|---|---|
| `GET /healthz` | 200 while the bridge is running, even if the Orbic isn't reachable yet. |
| `GET /api/status` | Everything the integration uses. 503 if Rayhunter can't be reached. |
| `GET /api/raw` | Rayhunter's full `/api/system-stats` and `/api/qmdl-manifest`. |
| `POST /api/recordings/start` | Used by the Start recording button. Refused while a recording is running. Only accepted from Home Assistant. |
| `POST /api/recordings/delete-old` | Used by the Delete old recordings button. Only accepted from Home Assistant. |

For an App Store install, replace `local-rayhunter-bridge` with the hostname from the app log.

## Help wanted

If you are in Europe, the Middle East, or Africa and want to help test or donate a TP-Link M7350 for development, please [open an issue](https://github.com/zaneprall/rayhunter_bridge/issues).

## License

See [LICENSE](LICENSE).
