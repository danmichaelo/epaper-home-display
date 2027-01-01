"""Configuration when running as a Home Assistant app.

The Supervisor validates the options against the schema in config.yaml and
writes them to /data/options.json before the app starts. The home location
comes from Home Assistant at startup (see homeassistant.py), through the
Supervisor's proxy and the app's SUPERVISOR_TOKEN.
"""

import json
from collections.abc import Mapping
from pathlib import Path

from .app import Config
from .departures import parse_quays
from .homeassistant import ACTION_RE, ENTITY_RE, SUPERVISOR_CORE_URL
from .sleep import parse_sleep_hours

OPTIONS_FILE = Path("/data/options.json")
INGRESS_PORT = 8099  # ingress_port in config.yaml


def config_from_options(path: Path, env: Mapping[str, str]) -> Config:
    options = json.loads(path.read_text())
    # The schema's list(90|270) makes the Supervisor write a string, like "270".
    rotation = str(options.get("rotation", Config.rotation))
    if rotation not in ("90", "270"):
        raise ValueError(f"{path}: rotation must be 90 or 270, not {rotation!r}")
    fetch_action = options.get("fetch_action") or None
    if fetch_action is not None and not ACTION_RE.match(fetch_action):
        raise ValueError(f'{path}: fetch_action must look like "esphome.device_fetch_now", not {fetch_action!r}')
    message_entity = options.get("message_entity") or None
    if message_entity is not None and not ENTITY_RE.match(message_entity):
        raise ValueError(f'{path}: message_entity must look like "sensor.hall_message", not {message_entity!r}')
    return Config(
        ingress_port=INGRESS_PORT,
        ha_url=env.get("EPAPER_HA_URL") or SUPERVISOR_CORE_URL,
        ha_token=env.get("SUPERVISOR_TOKEN"),
        fetch_action=fetch_action,
        message_entity=message_entity,
        quays=parse_quays(options.get("quays", []), f"{path}: quays"),
        show_credits=bool(options.get("show_credits", Config.show_credits)),
        rotation=int(rotation),
        sleep=parse_sleep_hours(options.get("sleep_from"), options.get("sleep_to"), f"{path}: sleep_from/sleep_to"),
        met_user_agent=options.get("met_user_agent") or Config.met_user_agent,
        entur_client_name=options.get("entur_client_name") or Config.entur_client_name,
    )
