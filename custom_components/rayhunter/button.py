"""Buttons for Rayhunter."""

from __future__ import annotations

from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import (
    AddConfigEntryEntitiesCallback,
)

from . import RayhunterConfigEntry
from .api import RayhunterApiError
from .const import DOMAIN
from .entity import RayhunterEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RayhunterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Rayhunter buttons."""

    coordinator = entry.runtime_data

    async_add_entities(
        [
            RayhunterStartRecordingButton(
                coordinator
            ),

            RayhunterDeleteOldRecordingsButton(
                coordinator
            ),
        ]
    )


def _mib(
    value: Any,
) -> str | None:
    """Format a byte count as MiB."""

    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
    ):
        return None

    return f"{value / (1024 ** 2):.1f} MB"


def _summary(
    result: dict[str, Any],
) -> str:
    """Describe a cleanup result."""

    days = result.get("older_than_days")
    deleted = int(result.get("deleted") or 0)
    kept_with_warnings = int(result.get("kept_with_warnings") or 0)
    kept_unchecked = int(result.get("kept_unchecked") or 0)

    if deleted:
        lines = [
            f"Deleted {deleted} "
            f"recording{'s' if deleted != 1 else ''} "
            f"older than {days} days."
        ]

    elif kept_with_warnings or kept_unchecked:
        lines = [
            f"No recordings were deleted. Every recording older than "
            f"{days} days was kept."
        ]

    else:
        lines = [
            f"No finished recordings are older than {days} days."
        ]

    if kept_with_warnings:
        lines.append(
            f"Kept {kept_with_warnings} that contain warnings."
        )

    if kept_unchecked:
        lines.append(
            f"Kept {kept_unchecked} whose analysis report could not be read."
        )

    before = _mib(result.get("free_bytes_before"))
    after = _mib(result.get("free_bytes_after"))

    if before and after:
        lines.append(
            f"Free space on the Orbic: {before} before, {after} now."
        )

    return "\n\n".join(lines)


class RayhunterDeleteOldRecordingsButton(
    RayhunterEntity,
    ButtonEntity,
):
    """Delete finished recordings older than the app's configured age."""

    _attr_name = "Delete old recordings"

    _attr_icon = "mdi:delete-clock"

    _attr_entity_category = (
        EntityCategory.CONFIG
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
            "_delete_old_recordings"
        )

    async def async_press(
        self,
    ) -> None:
        """Delete old recordings."""

        try:
            result = await (
                self.coordinator.client
                .async_delete_old_recordings()
            )

        except RayhunterApiError as exc:
            raise HomeAssistantError(
                f"Could not delete old Rayhunter recordings: {exc}"
            ) from exc

        persistent_notification.async_create(
            self.hass,
            _summary(result),
            title="Rayhunter recordings",
            notification_id=f"{DOMAIN}_delete_old_recordings",
        )

        await self.coordinator.async_request_refresh()


class RayhunterStartRecordingButton(
    RayhunterEntity,
    ButtonEntity,
):
    """Start a Rayhunter recording when none is running."""

    _attr_name = "Start recording"

    _attr_icon = "mdi:record-rec"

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
            "_start_recording"
        )

    async def async_press(
        self,
    ) -> None:
        """Start a recording."""

        try:
            await (
                self.coordinator.client
                .async_start_recording()
            )

        except RayhunterApiError as exc:
            raise HomeAssistantError(
                f"Could not start a Rayhunter recording: {exc}"
            ) from exc

        await self.coordinator.async_request_refresh()
