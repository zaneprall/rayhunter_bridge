"""HTTP client for the Rayhunter Bridge add-on."""

from __future__ import annotations

import asyncio
from typing import Any

from aiohttp import ClientError, ClientSession


class RayhunterApiError(Exception):
    """Base exception for Rayhunter Bridge communication."""


class RayhunterClient:
    """Client for the local Rayhunter Bridge API."""

    def __init__(
        self,
        session: ClientSession,
        base_url: str,
    ) -> None:
        """Initialize the client."""

        self._session = session
        self._base_url = base_url.rstrip("/")

    async def async_get_status(self) -> dict[str, Any]:
        """Fetch current Rayhunter state."""

        url = f"{self._base_url}/api/status"

        try:
            async with asyncio.timeout(8):
                response = await self._session.get(url)

                if response.status != 200:
                    body = await response.text()

                    raise RayhunterApiError(
                        f"Bridge returned HTTP {response.status}: "
                        f"{body[:300]}"
                    )

                data = await response.json()

        except TimeoutError as exc:
            raise RayhunterApiError(
                "Timed out communicating with Rayhunter Bridge"
            ) from exc

        except ClientError as exc:
            raise RayhunterApiError(
                f"Unable to communicate with Rayhunter Bridge: {exc}"
            ) from exc

        except ValueError as exc:
            raise RayhunterApiError(
                "Rayhunter Bridge returned invalid JSON"
            ) from exc

        if not isinstance(data, dict):
            raise RayhunterApiError(
                "Rayhunter Bridge returned an invalid response"
            )

        if data.get("available") is not True:
            raise RayhunterApiError(
                str(
                    data.get("error")
                    or "Rayhunter is unavailable"
                )
            )

        return data

    async def async_delete_old_recordings(self) -> dict[str, Any]:
        """Ask the bridge to delete old recordings."""

        # Reading each recording's analysis report can take a while.
        return await self._async_post(
            "/api/recordings/delete-old",
            timeout=300,
        )

    async def async_start_recording(self) -> dict[str, Any]:
        """Ask the bridge to start a Rayhunter recording."""

        return await self._async_post(
            "/api/recordings/start",
            timeout=30,
        )

    async def _async_post(
        self,
        path: str,
        timeout: float,
    ) -> dict[str, Any]:
        """POST to the bridge and return its JSON result."""

        url = f"{self._base_url}{path}"

        try:
            async with asyncio.timeout(timeout):
                response = await self._session.post(url)

                # Older bridge versions do not have this endpoint.
                if response.status in (404, 501):
                    response.release()

                    raise RayhunterApiError(
                        "This version of the Rayhunter Bridge app does not "
                        "support this. Update the Rayhunter Bridge app."
                    )

                try:
                    data = await response.json(content_type=None)

                except ValueError:
                    data = None

        except TimeoutError as exc:
            raise RayhunterApiError(
                "Timed out waiting for Rayhunter Bridge"
            ) from exc

        except ClientError as exc:
            raise RayhunterApiError(
                f"Unable to communicate with Rayhunter Bridge: {exc}"
            ) from exc

        if not isinstance(data, dict):
            raise RayhunterApiError(
                f"Rayhunter Bridge returned HTTP {response.status}"
            )

        if response.status != 200 or data.get("error"):
            raise RayhunterApiError(
                str(
                    data.get("error")
                    or f"Rayhunter Bridge returned HTTP {response.status}"
                )
            )

        return data
