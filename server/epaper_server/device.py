"""Tells the ESP32 to fetch the new frame, through the ESPHome native API."""

import logging

from aioesphomeapi import APIClient

_LOGGER = logging.getLogger(__name__)


async def call_action(host: str, encryption_key: str, action: str, port: int = 6053) -> None:
    """Run a user-defined API action (api: actions:) on the device."""
    client = APIClient(host, port, None, noise_psk=encryption_key)
    await client.connect(login=True)
    try:
        _entities, services = await client.list_entities_services()
        service = next((s for s in services if s.name == action), None)
        if service is None:
            names = ", ".join(s.name for s in services) or "none"
            raise LookupError(f"device has no '{action}' action (has: {names})")
        await client.execute_service(service, {})
        _LOGGER.debug("Called %s on %s", action, host)
    finally:
        await client.disconnect()
