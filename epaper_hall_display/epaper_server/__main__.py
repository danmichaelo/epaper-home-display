"""Entry point.

As a Home Assistant app, the configuration comes from the app options in
/data/options.json (see options.py). Otherwise it comes from environment
variables (see README): a .env file in the current directory (or a parent) is
loaded first, and variables already set in the environment take precedence.
"""

import asyncio
import logging
import os
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

from .app import Config, serve
from .departures import QuaySpec, load_quays
from .options import OPTIONS_FILE, config_from_options
from .sleep import parse_sleep_hours


def _optional_float(name: str) -> float | None:
    value = os.environ.get(name)
    return float(value) if value else None


def _bool(name: str, default: bool) -> bool:
    value = os.environ.get(name, "").strip().lower()
    if not value:
        return default
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be true or false, not {value!r}")


def _rotation() -> int:
    value = os.environ.get("EPAPER_ROTATION", "").strip()
    if not value:
        return Config.rotation
    if value not in ("90", "270"):
        raise ValueError(f"EPAPER_ROTATION must be 90 or 270, not {value!r}")
    return int(value)


def _quays_from_file() -> tuple[QuaySpec, ...]:
    path = Path(os.environ.get("EPAPER_QUAYS_FILE") or "quays.toml")
    if not path.exists():
        logging.getLogger(__name__).info("No %s; departures panel disabled", path)
        return ()
    return load_quays(path)


def config_from_env() -> Config:
    return Config(
        port=int(os.environ.get("EPAPER_PORT", "8080")),
        timezone=os.environ.get("EPAPER_TIMEZONE", "Europe/Oslo"),
        render_interval=int(os.environ.get("EPAPER_RENDER_INTERVAL", "60")),
        weather_interval=int(os.environ.get("EPAPER_WEATHER_INTERVAL", "900")),
        latitude=_optional_float("EPAPER_LATITUDE"),
        longitude=_optional_float("EPAPER_LONGITUDE"),
        ha_url=os.environ.get("EPAPER_HA_URL") or None,
        ha_token=os.environ.get("EPAPER_HA_TOKEN") or None,
        fetch_action=os.environ.get("EPAPER_FETCH_ACTION") or None,
        message_entity=os.environ.get("EPAPER_MESSAGE_ENTITY") or None,
        met_user_agent=os.environ.get("EPAPER_MET_USER_AGENT") or Config.met_user_agent,
        quays=_quays_from_file(),
        entur_client_name=os.environ.get("EPAPER_ENTUR_CLIENT_NAME") or Config.entur_client_name,
        show_credits=_bool("EPAPER_SHOW_CREDITS", Config.show_credits),
        rotation=_rotation(),
        sleep=parse_sleep_hours(
            os.environ.get("EPAPER_SLEEP_FROM"), os.environ.get("EPAPER_SLEEP_TO"), "EPAPER_SLEEP_FROM/EPAPER_SLEEP_TO"
        ),
    )


def main() -> None:
    options = Path(os.environ.get("EPAPER_OPTIONS_FILE") or OPTIONS_FILE)
    if not options.exists():
        load_dotenv(find_dotenv(usecwd=True))
    logging.basicConfig(
        level=os.environ.get("EPAPER_LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    config = config_from_options(options, os.environ) if options.exists() else config_from_env()
    try:
        asyncio.run(serve(config))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
