#!/usr/bin/env python3
"""
Rayhunter -> Home Assistant local API bridge.

The Home Assistant add-on owns:

    Orbic USB
        -> ADB
        -> TCP forward
        -> Rayhunter HTTP API

This process exposes an API to the Home Assistant custom integration.
It is read-only apart from deleting old recordings, which only Home
Assistant itself may request.

MQTT is not used.
"""

from __future__ import annotations

import json
import os
import random
import signal
import socket
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


BRIDGE_VERSION = "1.2.1"
API_VERSION = 1

BASE = os.getenv(
    "RAYHUNTER_BASE",
    "http://127.0.0.1:18080",
).rstrip("/")

HTTP_TIMEOUT = max(
    0.5,
    float(os.getenv("HTTP_TIMEOUT", "3")),
)

HTTP_RETRIES = max(
    1,
    int(os.getenv("HTTP_RETRIES", "3")),
)

HTTP_BACKOFF_BASE = max(
    0.05,
    float(os.getenv("HTTP_BACKOFF_BASE", "0.4")),
)

DEVICE_ID = os.getenv(
    "DEVICE_ID",
    "rayhunter_orbic",
)

DEVICE_NAME = os.getenv(
    "DEVICE_NAME",
    "Rayhunter (Orbic)",
)



def env_int(
    name: str,
    default: int,
    minimum: int,
) -> int:
    """Read an integer app option passed in by run.sh."""

    try:
        value = int(
            os.getenv(
                name,
                str(default),
            )
        )

    except ValueError:
        value = default

    return max(
        minimum,
        value,
    )


# Storage cleanup options. See delete_recordings().
DELETE_OLDER_THAN_DAYS = env_int(
    "DELETE_OLDER_THAN_DAYS",
    14,
    1,
)

AUTO_CLEANUP = (
    os.getenv(
        "AUTO_CLEANUP",
        "false",
    ).strip().lower()
    == "true"
)

AUTO_CLEANUP_FREE_MB = env_int(
    "AUTO_CLEANUP_FREE_MB",
    20,
    2,
)

AUTO_CLEANUP_INTERVAL = env_int(
    "AUTO_CLEANUP_INTERVAL",
    60,
    5,
)

# Deleting and reading full analysis reports can take longer than the
# status calls.
CLEANUP_HTTP_TIMEOUT = 30.0

# Rayhunter's stop_reason when it stops a recording because the disk
# is full or nearly full.
DISK_STOP_MARKERS = (
    "disk space critically low",
    "disk full",
)

API_BIND = "0.0.0.0"
API_PORT = 8099

SEVERITY = {
    "Informational": 0,
    "Low": 1,
    "Medium": 2,
    "High": 3,
}

_shutdown = threading.Event()
_last_summary = ""

_cleanup_lock = threading.Lock()
_last_cleanup: dict[str, Any] | None = None

# Finished recordings do not change, so whether one contains warnings
# only has to be read once.
_warning_cache: dict[str, bool] = {}

# Set while Rayhunter is stopped because the disk filled up.
_restart_pending = False


def backoff(attempt: int) -> None:
    """Sleep between Rayhunter HTTP retries."""

    delay = HTTP_BACKOFF_BASE * (
        2 ** max(0, attempt - 1)
    )

    time.sleep(
        min(
            5.0,
            delay
            + random.uniform(
                0,
                delay / 2,
            ),
        )
    )


def http_get(path: str) -> str:
    """Fetch text from the forwarded Rayhunter API."""

    request = Request(
        f"{BASE}{path}",
        headers={
            "User-Agent":
                f"rayhunter-bridge/{BRIDGE_VERSION}",
        },
    )

    last_error: Exception | None = None

    for attempt in range(
        1,
        HTTP_RETRIES + 1,
    ):
        try:
            with urlopen(
                request,
                timeout=HTTP_TIMEOUT,
            ) as response:
                return response.read().decode(
                    "utf-8",
                    "replace",
                )

        except (
            HTTPError,
            URLError,
            TimeoutError,
            OSError,
        ) as exc:
            last_error = exc

            if attempt < HTTP_RETRIES:
                backoff(attempt)

    raise RuntimeError(
        f"GET {path} failed: {last_error}"
    )


def json_get(path: str) -> Any:
    """Fetch and decode JSON from Rayhunter."""

    try:
        return json.loads(
            http_get(path)
        )

    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"Invalid JSON from {path}: {exc}"
        ) from exc


def parse_report(
    text: str,
) -> dict[str, Any]:
    """
    Parse Rayhunter analysis NDJSON.

    Report version 2:

        line 1: ReportMetadata
        line 2+: AnalysisRow

    Informational events are not warnings.
    Low, Medium, and High events are warnings.
    """

    highest = "Informational"

    warning_count = 0

    last_warning = None
    last_warning_time = None

    report_version = None

    first = True

    for raw_line in text.splitlines():

        if not raw_line.strip():
            continue

        try:
            row = json.loads(
                raw_line
            )

        except json.JSONDecodeError:
            continue

        if not isinstance(
            row,
            dict,
        ):
            continue

        if first:
            first = False

            report_version = row.get(
                "report_version"
            )

            continue

        events = row.get(
            "events"
        )

        if not isinstance(
            events,
            list,
        ):
            continue

        timestamp = row.get(
            "packet_timestamp"
        )

        for event in events:

            if not isinstance(
                event,
                dict,
            ):
                continue

            event_type = event.get(
                "event_type"
            )

            if not isinstance(
                event_type,
                str,
            ):
                continue

            if event_type not in SEVERITY:
                continue

            if SEVERITY[event_type] == 0:
                continue

            warning_count += 1

            if (
                SEVERITY[event_type]
                >
                SEVERITY[highest]
            ):
                highest = event_type

            message = str(
                event.get("message")
                or ""
            ).strip()

            last_warning = (
                message
                or None
            )

            last_warning_time = (
                str(timestamp)
                if timestamp
                else None
            )

    return {
        "active_warning":
            warning_count > 0,

        "severity":
            (
                "clear"
                if warning_count == 0
                else highest.lower()
            ),

        "warning_count":
            warning_count,

        "last_warning":
            last_warning,

        "last_warning_time":
            last_warning_time,

        "report_version":
            report_version,
    }


def newest_completed_entry(
    entries: list[Any],
) -> dict[str, Any] | None:
    """Return the newest completed manifest entry."""

    valid_entries = [
        entry
        for entry in entries
        if isinstance(entry, dict)
    ]

    if not valid_entries:
        return None

    def sort_value(
        entry: dict[str, Any],
    ) -> str:
        return str(
            entry.get("start_time")
            or entry.get("name")
            or ""
        )

    return max(
        valid_entries,
        key=sort_value,
    )


def http_post(
    path: str,
) -> tuple[int, str]:
    """
    POST to the forwarded Rayhunter API.

    Not retried, because these calls change Rayhunter's state.
    HTTP error statuses are returned; connection failures raise.
    """

    request = Request(
        f"{BASE}{path}",
        data=b"",
        method="POST",
        headers={
            "User-Agent":
                f"rayhunter-bridge/{BRIDGE_VERSION}",
        },
    )

    try:
        with urlopen(
            request,
            timeout=CLEANUP_HTTP_TIMEOUT,
        ) as response:
            return (
                response.status,
                response.read(4096).decode(
                    "utf-8",
                    "replace",
                ),
            )

    except HTTPError as exc:
        return (
            exc.code,
            exc.read(4096).decode(
                "utf-8",
                "replace",
            ),
        )

    except (
        URLError,
        TimeoutError,
        OSError,
    ) as exc:
        raise RuntimeError(
            f"POST {path} failed: {exc}"
        ) from exc


def parse_time(
    value: Any,
) -> datetime | None:
    """Parse a Rayhunter timestamp. Returns None if it has no offset."""

    if not isinstance(
        value,
        str,
    ):
        return None

    try:
        parsed = datetime.fromisoformat(
            value.strip()
        )

    except ValueError:
        return None

    if parsed.tzinfo is None:
        return None

    return parsed


def device_now() -> datetime:
    """
    Current time on Rayhunter's clock.

    Recording times use this clock, so ages measured against it stay
    correct even when the Orbic's clock is wrong. Falls back to the
    bridge's clock if Rayhunter does not report it.
    """

    try:
        value = json_get(
            "/api/time"
        )

    except RuntimeError:
        value = None

    if isinstance(
        value,
        dict,
    ):
        parsed = parse_time(
            value.get(
                "adjusted_time"
            )
        )

        if parsed is not None:
            return parsed

    return datetime.now(
        timezone.utc
    )


def recording_end_time(
    entry: dict[str, Any],
) -> datetime | None:
    """When a recording last received data."""

    for key in (
        "last_message_time",
        "start_time",
    ):
        parsed = parse_time(
            entry.get(key)
        )

        if parsed is not None:
            return parsed

    # Recording names are the Unix time the recording started.
    try:
        return datetime.fromtimestamp(
            int(
                str(
                    entry.get("name")
                )
            ),
            timezone.utc,
        )

    except (
        TypeError,
        ValueError,
        OverflowError,
        OSError,
    ):
        return None


def stopped_for_disk_space(
    entry: dict[str, Any] | None,
) -> bool:
    """Whether Rayhunter stopped this recording because the disk filled."""

    if not isinstance(
        entry,
        dict,
    ):
        return False

    reason = str(
        entry.get("stop_reason")
        or ""
    ).lower()

    return any(
        marker in reason
        for marker in DISK_STOP_MARKERS
    )


def free_bytes() -> int | None:
    """Free space on the Orbic's recording partition."""

    stats = json_get(
        "/api/system-stats"
    )

    if not isinstance(
        stats,
        dict,
    ):
        return None

    disk = stats.get(
        "disk_stats"
    )

    if not isinstance(
        disk,
        dict,
    ):
        return None

    value = disk.get(
        "available_bytes"
    )

    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
    ):
        return int(value)

    return None


def row_has_warning(
    row: dict[str, Any],
) -> bool:
    """Whether an analysis row contains a Low, Medium, or High event."""

    events = row.get(
        "events"
    )

    if not isinstance(
        events,
        list,
    ):
        return False

    for event in events:

        if not isinstance(
            event,
            dict,
        ):
            continue

        event_type = event.get(
            "event_type"
        )

        if (
            isinstance(event_type, str)
            and SEVERITY.get(event_type, 0) > 0
        ):
            return True

    return False


def recording_has_warnings(
    name: str,
) -> bool | None:
    """
    Read a finished recording's analysis report.

    Returns None if the report is missing or cannot be read, so the
    caller keeps the recording.
    """

    if name in _warning_cache:
        return _warning_cache[name]

    request = Request(
        f"{BASE}/api/analysis-report/{quote(name, safe='')}",
        headers={
            "User-Agent":
                f"rayhunter-bridge/{BRIDGE_VERSION}",
        },
    )

    found_metadata = False

    try:
        with urlopen(
            request,
            timeout=CLEANUP_HTTP_TIMEOUT,
        ) as response:

            for raw_line in response:

                line = raw_line.strip()

                if not line:
                    continue

                try:
                    row = json.loads(
                        line
                    )

                except json.JSONDecodeError:
                    return None

                if not isinstance(
                    row,
                    dict,
                ):
                    return None

                # Line 1 is the report metadata.
                if not found_metadata:
                    found_metadata = True
                    continue

                if row_has_warning(row):
                    _warning_cache[name] = True
                    return True

    except (
        HTTPError,
        URLError,
        TimeoutError,
        OSError,
    ):
        return None

    if not found_metadata:
        return None

    _warning_cache[name] = False

    return False


def delete_recordings(
    *,
    trigger: str,
    older_than_days: int | None = None,
    min_free_bytes: int | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    """
    Delete finished recordings, oldest first.

    Never deleted:

      - the current recording
      - recordings whose analysis report contains a warning
      - recordings whose analysis report cannot be read

    older_than_days:
        Only recordings that last received data more than this many
        days ago, measured on Rayhunter's clock.

    min_free_bytes:
        Stop once Rayhunter reports at least this much free space.

    limit:
        Delete at most this many recordings.

    The caller must hold _cleanup_lock.
    """

    manifest = json_get(
        "/api/qmdl-manifest"
    )

    if not isinstance(
        manifest,
        dict,
    ):
        raise RuntimeError(
            "/api/qmdl-manifest "
            "did not return an object"
        )

    entries = manifest.get(
        "entries"
    )

    if not isinstance(
        entries,
        list,
    ):
        entries = []

    current = manifest.get(
        "current_entry"
    )

    current_name = (
        current.get("name")
        if isinstance(current, dict)
        else None
    )

    candidates: list[tuple[datetime, str]] = []

    for entry in entries:

        if not isinstance(
            entry,
            dict,
        ):
            continue

        name = entry.get(
            "name"
        )

        if (
            not isinstance(name, str)
            or not name
            or name == current_name
        ):
            continue

        ended = recording_end_time(
            entry
        )

        if ended is None:
            continue

        candidates.append(
            (
                ended,
                name,
            )
        )

    candidates.sort()

    if older_than_days is not None:

        cutoff = (
            device_now()
            - timedelta(days=older_than_days)
        )

        candidates = [
            candidate
            for candidate in candidates
            if candidate[0] < cutoff
        ]

    free_before = free_bytes()

    deleted = 0
    kept_with_warnings = 0
    kept_unchecked = 0
    error = None

    for _ended, name in candidates:

        if (
            limit is not None
            and deleted >= limit
        ):
            break

        if min_free_bytes is not None:

            free = free_bytes()

            if (
                free is None
                or free >= min_free_bytes
            ):
                break

        has_warnings = recording_has_warnings(
            name
        )

        if has_warnings is None:
            kept_unchecked += 1
            continue

        if has_warnings:
            kept_with_warnings += 1
            continue

        try:
            status, body = http_post(
                f"/api/delete-recording/{quote(name, safe='')}"
            )

        except RuntimeError as exc:
            error = str(exc)
            break

        _warning_cache.pop(
            name,
            None,
        )

        # 400: Rayhunter no longer has this recording.
        if status == 400:
            continue

        if status not in (200, 202):
            error = (
                f"Rayhunter did not delete recording {name}: "
                f"HTTP {status} {body.strip()[:200]}"
            )
            break

        deleted += 1

        print(
            "[cleanup] "
            f"Deleted recording {name} ({trigger}).",
            flush=True,
        )

    try:
        free_after = free_bytes()

    except RuntimeError:
        free_after = None

    return {
        "time":
            datetime.now(
                timezone.utc
            ).isoformat(
                timespec="seconds"
            ),

        "trigger":
            trigger,

        "older_than_days":
            older_than_days,

        "deleted":
            deleted,

        "kept_with_warnings":
            kept_with_warnings,

        "kept_unchecked":
            kept_unchecked,

        "free_bytes_before":
            free_before,

        "free_bytes_after":
            free_after,

        "error":
            error,
    }


def auto_cleanup_once() -> str | None:
    """
    One round of automatic cleanup.

    Deletes at most one recording per round. Free space on the Orbic
    is not always reported right after a delete, so this avoids
    deleting more than needed.

    Returns a message to log, or None.
    """

    global _last_cleanup
    global _restart_pending

    keep_free = (
        AUTO_CLEANUP_FREE_MB
        * 1024
        * 1024
    )

    manifest = json_get(
        "/api/qmdl-manifest"
    )

    if not isinstance(
        manifest,
        dict,
    ):
        raise RuntimeError(
            "/api/qmdl-manifest "
            "did not return an object"
        )

    entries = manifest.get(
        "entries"
    )

    if not isinstance(
        entries,
        list,
    ):
        entries = []

    # Note this before deleting anything, because the recording that
    # Rayhunter stopped may be one of the recordings deleted.
    if isinstance(
        manifest.get("current_entry"),
        dict,
    ):
        _restart_pending = False

    elif stopped_for_disk_space(
        newest_completed_entry(entries)
    ):
        _restart_pending = True

    free = free_bytes()

    if free is None:
        return (
            "Rayhunter does not report free space; "
            "automatic cleanup is paused."
        )

    if free < keep_free:

        if not _cleanup_lock.acquire(
            blocking=False
        ):
            return None

        try:
            result = delete_recordings(
                trigger="automatic",
                min_free_bytes=keep_free,
                limit=1,
            )

        finally:
            _cleanup_lock.release()

        if (
            result["deleted"]
            or result["error"]
        ):
            _last_cleanup = result

        if result["error"]:
            return (
                "Automatic cleanup failed: "
                f"{result['error']}"
            )

        if not result["deleted"]:
            return (
                f"Less than {AUTO_CLEANUP_FREE_MB} MB is free, but every "
                "finished recording contains warnings or could not be "
                "checked. Nothing was deleted."
            )

        return None

    if _restart_pending:

        status, body = http_post(
            "/api/start-recording"
        )

        if status in (200, 202):
            _restart_pending = False

            return (
                "Restarted recording. Rayhunter had stopped it "
                "because the disk was full."
            )

        return (
            "Could not restart recording: "
            f"HTTP {status} {body.strip()[:200]}"
        )

    return None


def auto_cleanup_loop() -> None:
    """Run automatic cleanup until the bridge stops."""

    last_message = None

    while not _shutdown.wait(
        AUTO_CLEANUP_INTERVAL
    ):

        try:
            message = auto_cleanup_once()

        except Exception as exc:
            message = (
                "Automatic cleanup check failed: "
                f"{exc}"
            )

        if (
            message
            and message != last_message
        ):
            print(
                f"[cleanup] {message}",
                flush=True,
            )

        last_message = message


def start_recording() -> tuple[int, dict[str, Any]]:
    """
    Start a Rayhunter recording.

    Refused while a recording is running: Rayhunter would end it and
    start a new one, which resets the current warning state.
    """

    manifest = json_get(
        "/api/qmdl-manifest"
    )

    if (
        isinstance(manifest, dict)
        and isinstance(
            manifest.get("current_entry"),
            dict,
        )
    ):
        return (
            409,
            {
                "error":
                    "Rayhunter is already recording.",
            },
        )

    status, body = http_post(
        "/api/start-recording"
    )

    if status in (200, 202):

        print(
            "[bridge] Started recording.",
            flush=True,
        )

        return (
            200,
            {
                "started":
                    True,
            },
        )

    if status == 507:
        return (
            507,
            {
                "error":
                    "Not enough free space on the Orbic to start "
                    f"recording: {body.strip()[:200]}",
            },
        )

    return (
        502,
        {
            "error":
                "Rayhunter did not start recording: "
                f"HTTP {status} {body.strip()[:200]}",
        },
    )


def home_assistant_addresses() -> set[str]:
    """
    Addresses allowed to delete recordings.

    Home Assistant Core reaches apps from the Supervisor network
    gateway, which the hostname "homeassistant" resolves to. Other
    apps have their own addresses on that network and are refused.
    """

    addresses = {
        "127.0.0.1",
    }

    try:
        addresses.update(
            socket.gethostbyname_ex(
                "homeassistant"
            )[2]
        )

    except OSError:
        addresses.add(
            "172.30.32.1"
        )

    return addresses


def build_status() -> dict[str, Any]:
    """
    Build the Home Assistant-facing state object.

    We expose:

      - normalized high-value fields
      - complete /api/system-stats payload
      - complete current ManifestEntry
      - complete newest completed ManifestEntry
      - recording counts

    We intentionally do not embed every historical manifest entry
    because that list grows without bound.

    Communication failures raise rather than returning a false
    "safe" state.
    """

    stats = json_get(
        "/api/system-stats"
    )

    manifest = json_get(
        "/api/qmdl-manifest"
    )

    if not isinstance(
        stats,
        dict,
    ):
        raise RuntimeError(
            "/api/system-stats "
            "did not return an object"
        )

    if not isinstance(
        manifest,
        dict,
    ):
        raise RuntimeError(
            "/api/qmdl-manifest "
            "did not return an object"
        )

    runtime = stats.get(
        "runtime_metadata"
    )

    if not isinstance(
        runtime,
        dict,
    ):
        runtime = {}

    battery = stats.get(
        "battery_status"
    )

    if not isinstance(
        battery,
        dict,
    ):
        battery = {}

    disk_stats = stats.get(
        "disk_stats"
    )

    if not isinstance(
        disk_stats,
        dict,
    ):
        disk_stats = {}

    memory_stats = stats.get(
        "memory_stats"
    )

    if not isinstance(
        memory_stats,
        dict,
    ):
        memory_stats = {}

    entries = manifest.get(
        "entries"
    )

    if not isinstance(
        entries,
        list,
    ):
        entries = []

    current = manifest.get(
        "current_entry"
    )

    if not isinstance(
        current,
        dict,
    ):
        current = None

    latest_completed = (
        newest_completed_entry(
            entries
        )
    )

    recording = (
        current is not None
    )

    current_recording = None

    if (
        current is not None
        and current.get("name")
        is not None
    ):
        current_recording = str(
            current["name"]
        )

    completed_count = len(
        [
            entry
            for entry in entries
            if isinstance(entry, dict)
        ]
    )

    total_count = (
        completed_count
        + (1 if recording else 0)
    )

    status: dict[str, Any] = {
        # Bridge metadata.
        "api_version":
            API_VERSION,

        "bridge_version":
            BRIDGE_VERSION,

        "device_id":
            DEVICE_ID,

        "device_name":
            DEVICE_NAME,

        # Availability / recording state.
        "available":
            True,

        "recording":
            recording,

        "current_recording":
            current_recording,

        "completed_recording_count":
            completed_count,

        "total_recording_count":
            total_count,

        # Warning state.
        "active_warning":
            False,

        "severity":
            "clear",

        "warning_count":
            0,

        "last_warning":
            None,

        "last_warning_time":
            None,

        "report_version":
            None,

        # Common device fields promoted to top level.
        "battery_level":
            battery.get("level"),

        "plugged_in":
            battery.get(
                "is_plugged_in"
            ),

        "rayhunter_version":
            runtime.get(
                "rayhunter_version"
            ),

        "system_os":
            runtime.get(
                "system_os"
            ),

        "arch":
            runtime.get(
                "arch"
            ),

        # Exact current Rayhunter system-stats sections.
        "disk_stats":
            disk_stats,

        "memory_stats":
            memory_stats,

        "runtime_metadata":
            runtime,

        "battery_status":
            battery,

        # Bounded recording metadata.
        "current_entry":
            current,

        "latest_completed_entry":
            latest_completed,

        # Storage cleanup settings and the last cleanup result.
        "storage_cleanup": {
            "delete_older_than_days":
                DELETE_OLDER_THAN_DAYS,

            "auto_cleanup":
                AUTO_CLEANUP,

            "auto_cleanup_free_mb":
                AUTO_CLEANUP_FREE_MB,

            "last_cleanup":
                _last_cleanup,
        },

        # Exact source endpoint names, useful for diagnostics.
        "source_endpoints": [
            "/api/system-stats",
            "/api/qmdl-manifest",
            (
                "/api/analysis-report/live"
                if recording
                else None
            ),
        ],
    }

    # Remove null endpoint marker.
    status["source_endpoints"] = [
        endpoint
        for endpoint
        in status["source_endpoints"]
        if endpoint is not None
    ]

    if recording:

        report = http_get(
            "/api/analysis-report/live"
        )

        status.update(
            parse_report(report)
        )

    return status


def build_raw() -> dict[str, Any]:
    """
    Return exact upstream JSON payloads.

    This endpoint is for manual diagnostics and is NOT polled by
    Home Assistant, because the historical manifest can grow large.
    """

    return {
        "system_stats":
            json_get(
                "/api/system-stats"
            ),

        "qmdl_manifest":
            json_get(
                "/api/qmdl-manifest"
            ),
    }


class Handler(
    BaseHTTPRequestHandler
):
    """Internal Rayhunter Bridge API."""

    server_version = (
        "RayhunterBridge/1.2"
    )

    def log_message(
        self,
        _format: str,
        *_args: Any,
    ) -> None:
        """Suppress standard HTTP request logging."""

        return

    def send_json(
        self,
        status_code: int,
        value: Any,
    ) -> None:
        """Send a JSON response."""

        body = json.dumps(
            value,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode(
            "utf-8"
        )

        self.send_response(
            status_code
        )

        self.send_header(
            "Content-Type",
            "application/json",
        )

        self.send_header(
            "Content-Length",
            str(len(body)),
        )

        self.send_header(
            "Cache-Control",
            "no-store",
        )

        self.end_headers()

        self.wfile.write(
            body
        )

    def do_GET(
        self,
    ) -> None:
        """Handle supported GET endpoints."""

        if self.path not in (
            "/api/status",
            "/api/raw",
            "/healthz",
        ):
            self.send_json(
                404,
                {
                    "error":
                        "not found",
                },
            )

            return

        # Liveness of the bridge itself. It does not contact Rayhunter, so
        # startup does not fail while the Orbic is still booting;
        # /api/status reports whether Rayhunter is reachable.
        if self.path == "/healthz":
            self.send_json(
                200,
                {
                    "ok":
                        True,

                    "api_version":
                        API_VERSION,

                    "bridge_version":
                        BRIDGE_VERSION,
                },
            )

            return

        try:

            if self.path == "/api/raw":
                self.send_json(
                    200,
                    build_raw(),
                )

                return

            status = build_status()

        except Exception as exc:

            print(
                "[bridge] "
                f"request failed: {exc}",
                flush=True,
            )

            self.send_json(
                503,
                {
                    "available":
                        False,

                    "error":
                        str(exc),
                },
            )

            return

        global _last_summary

        warning = (
            "ON"
            if status[
                "active_warning"
            ]
            else "OFF"
        )

        summary = (
            "hb=ok "
            f"recording="
            f"{'yes' if status['recording'] else 'no'} "
            f"severity={status['severity']} "
            f"warning={warning} "
            f"count={status['warning_count']} "
            f"recordings={status['total_recording_count']}"
        )

        if summary != _last_summary:

            print(
                summary,
                flush=True,
            )

            _last_summary = (
                summary
            )

        self.send_json(
            200,
            status,
        )

    def do_POST(
        self,
    ) -> None:
        """Start a recording or delete old ones when Home Assistant asks."""

        global _last_cleanup

        if self.path not in (
            "/api/recordings/delete-old",
            "/api/recordings/start",
        ):
            self.send_json(
                404,
                {
                    "error":
                        "not found",
                },
            )

            return

        if (
            self.client_address[0]
            not in home_assistant_addresses()
        ):
            self.send_json(
                403,
                {
                    "error":
                        "Only Home Assistant may change recordings.",
                },
            )

            return

        if self.path == "/api/recordings/start":

            try:
                status_code, result = start_recording()

            except Exception as exc:

                print(
                    "[bridge] "
                    f"Start recording request failed: {exc}",
                    flush=True,
                )

                self.send_json(
                    503,
                    {
                        "error":
                            str(exc),
                    },
                )

                return

            self.send_json(
                status_code,
                result,
            )

            return

        if not _cleanup_lock.acquire(
            blocking=False
        ):
            self.send_json(
                409,
                {
                    "error":
                        "A cleanup is already running.",
                },
            )

            return

        try:
            result = delete_recordings(
                trigger="button",
                older_than_days=DELETE_OLDER_THAN_DAYS,
            )

        except Exception as exc:

            print(
                "[cleanup] "
                f"Delete request failed: {exc}",
                flush=True,
            )

            self.send_json(
                503,
                {
                    "error":
                        str(exc),
                },
            )

            return

        finally:
            _cleanup_lock.release()

        _last_cleanup = result

        self.send_json(
            (
                502
                if result["error"]
                else 200
            ),
            result,
        )


def stop(
    _sig: int,
    _frame: Any,
) -> None:
    """Handle container shutdown."""

    _shutdown.set()


def main() -> None:
    """Run the bridge API."""

    signal.signal(
        signal.SIGINT,
        stop,
    )

    signal.signal(
        signal.SIGTERM,
        stop,
    )

    server = ThreadingHTTPServer(
        (
            API_BIND,
            API_PORT,
        ),
        Handler,
    )

    server.timeout = 0.5

    print(
        "[bridge] local API listening on "
        f"{API_BIND}:{API_PORT}; "
        "MQTT not used",
        flush=True,
    )

    print(
        "[bridge] Delete old recordings removes recordings older than "
        f"{DELETE_OLDER_THAN_DAYS} days; automatic cleanup is "
        + (
            f"on (keeps {AUTO_CLEANUP_FREE_MB} MB free)"
            if AUTO_CLEANUP
            else "off"
        )
        + ".",
        flush=True,
    )

    if AUTO_CLEANUP:
        threading.Thread(
            target=auto_cleanup_loop,
            name="auto-cleanup",
            daemon=True,
        ).start()

    try:

        while not _shutdown.is_set():

            server.handle_request()

    finally:

        server.server_close()


if __name__ == "__main__":
    main()
