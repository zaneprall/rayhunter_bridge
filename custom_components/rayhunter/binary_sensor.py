"""Binary sensors for Rayhunter."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import (
    AddConfigEntryEntitiesCallback,
)

from . import RayhunterConfigEntry
from .entity import RayhunterEntity
from .sensor import (
    _nested_dict,
    _parse_rayhunter_size_bytes,
)


# Storage low turns on below this much free space. Rayhunter itself
# stops recording below 1 MB.
STORAGE_LOW_BYTES = 10 * 1024 * 1024

# Rayhunter's stop_reason when it stops a recording because the disk
# is full or nearly full.
DISK_STOP_MARKERS = (
    "disk space critically low",
    "disk full",
)


def _current_entry(
    data: dict[str, Any],
) -> dict[str, Any]:
    """Return current recording manifest entry."""

    value = data.get(
        "current_entry"
    )

    if isinstance(
        value,
        dict,
    ):
        return value

    return {}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RayhunterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Rayhunter binary sensors."""

    coordinator = entry.runtime_data

    async_add_entities(
        [
            RayhunterActiveWarningSensor(
                coordinator
            ),

            RayhunterRecordingSensor(
                coordinator
            ),

            RayhunterChargingSensor(
                coordinator
            ),

            RayhunterCurrentRecordingCompressedSensor(
                coordinator
            ),

            RayhunterStorageLowSensor(
                coordinator
            ),
        ]
    )


class RayhunterActiveWarningSensor(
    RayhunterEntity,
    BinarySensorEntity,
):
    """Whether Rayhunter has an active warning."""

    _attr_name = "Active warning"

    _attr_device_class = (
        BinarySensorDeviceClass.SAFETY
    )

    def __init__(
        self,
        coordinator,
    ) -> None:
        """Initialize entity."""

        super().__init__(
            coordinator
        )

        self._attr_unique_id = (
            f"{coordinator.data['device_id']}"
            "_active_warning"
        )

    @property
    def is_on(
        self,
    ) -> bool | None:
        """Return warning state, or None while nothing is recording."""

        # Rayhunter only analyzes the recording in progress. Without one
        # nothing is being checked, so do not report Safe.
        if not self.coordinator.data.get(
            "recording"
        ):
            return None

        return bool(
            self.coordinator.data.get(
                "active_warning",
                False,
            )
        )

    @property
    def extra_state_attributes(
        self,
    ) -> dict[str, Any]:
        """Return warning details."""

        data = self.coordinator.data

        return {
            "severity":
                data.get(
                    "severity"
                ),

            "warning_count":
                data.get(
                    "warning_count"
                ),

            "last_warning":
                data.get(
                    "last_warning"
                ),

            "last_warning_time":
                data.get(
                    "last_warning_time"
                ),

            "current_recording":
                data.get(
                    "current_recording"
                ),
        }


class RayhunterRecordingSensor(
    RayhunterEntity,
    BinarySensorEntity,
):
    """Whether Rayhunter is recording."""

    _attr_name = "Recording"

    _attr_device_class = (
        BinarySensorDeviceClass.RUNNING
    )

    def __init__(
        self,
        coordinator,
    ) -> None:
        """Initialize entity."""

        super().__init__(
            coordinator
        )

        self._attr_unique_id = (
            f"{coordinator.data['device_id']}"
            "_recording"
        )

    @property
    def is_on(
        self,
    ) -> bool:
        """Return recording state."""

        return bool(
            self.coordinator.data.get(
                "recording",
                False,
            )
        )


class RayhunterChargingSensor(
    RayhunterEntity,
    BinarySensorEntity,
):
    """
    Whether the Orbic is charging.

    Rayhunter reports this as is_plugged_in, but on the Orbic it reads
    the charger's enable flag, which turns off once the battery is
    full. It is not a plug sensor, and while the bridge can reach the
    Orbic over USB the Orbic is always plugged in.
    """

    _attr_name = "Charging"

    _attr_device_class = (
        BinarySensorDeviceClass.BATTERY_CHARGING
    )

    def __init__(
        self,
        coordinator,
    ) -> None:
        """Initialize entity."""

        super().__init__(
            coordinator
        )

        # Unchanged from when this was "Plugged in", so the entity ID and
        # history carry over.
        self._attr_unique_id = (
            f"{coordinator.data['device_id']}"
            "_plugged_in"
        )

    @property
    def is_on(
        self,
    ) -> bool | None:
        """Return charging state."""

        value = self.coordinator.data.get(
            "plugged_in"
        )

        if value is None:
            return None

        return bool(value)


class RayhunterCurrentRecordingCompressedSensor(
    RayhunterEntity,
    BinarySensorEntity,
):
    """Whether the current recording is compressed."""

    _attr_name = "Current recording compressed"

    _attr_entity_category = (
        EntityCategory.DIAGNOSTIC
    )

    _attr_icon = "mdi:archive"

    def __init__(
        self,
        coordinator,
    ) -> None:
        """Initialize entity."""

        super().__init__(
            coordinator
        )

        self._attr_unique_id = (
            f"{coordinator.data['device_id']}"
            "_current_recording_compressed"
        )

    @property
    def is_on(
        self,
    ) -> bool | None:
        """Return recording compression state."""

        entry = _current_entry(
            self.coordinator.data
        )

        if not entry:
            return None

        value = entry.get(
            "compressed"
        )

        if value is None:
            return None

        return bool(value)


class RayhunterStorageLowSensor(
    RayhunterEntity,
    BinarySensorEntity,
):
    """Whether the Orbic is running out of space for recordings."""

    _attr_name = "Storage low"

    _attr_device_class = (
        BinarySensorDeviceClass.PROBLEM
    )

    def __init__(
        self,
        coordinator,
    ) -> None:
        """Initialize entity."""

        super().__init__(
            coordinator
        )

        self._attr_unique_id = (
            f"{coordinator.data['device_id']}"
            "_storage_low"
        )

    def _reason(
        self,
    ) -> str | None:
        """Return why storage is low, or None."""

        data = self.coordinator.data

        disk = _nested_dict(
            data,
            "disk_stats",
        )

        free = disk.get(
            "available_bytes"
        )

        if (
            not isinstance(free, (int, float))
            or isinstance(free, bool)
        ):
            free = _parse_rayhunter_size_bytes(
                disk.get(
                    "available_size"
                )
            )

        latest = _nested_dict(
            data,
            "latest_completed_entry",
        )

        stop_reason = str(
            latest.get("stop_reason")
            or ""
        ).lower()

        if (
            not data.get("recording")
            and any(
                marker in stop_reason
                for marker in DISK_STOP_MARKERS
            )
        ):
            return "recording_stopped"

        if (
            free is not None
            and free < STORAGE_LOW_BYTES
        ):
            return "low_free_space"

        return None

    @property
    def is_on(
        self,
    ) -> bool:
        """Return storage state."""

        return self._reason() is not None

    @property
    def extra_state_attributes(
        self,
    ) -> dict[str, Any]:
        """Explain the state."""

        return {
            "reason":
                self._reason(),
        }
