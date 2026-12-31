"""Entry point: configuration comes from environment variables (see README).

A .env file in the current directory (or a parent) is loaded first; variables
already set in the environment take precedence over it.
"""

import asyncio
import logging
import os
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

from .app import Config, serve
from .departures import QuaySpec, load_quays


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
        device_host=os.environ.get("EPAPER_DEVICE_HOST") or None,
        device_key=os.environ.get("EPAPER_DEVICE_KEY") or None,
        met_user_agent=os.environ.get("EPAPER_MET_USER_AGENT") or Config.met_user_agent,
        quays=_quays_from_file(),
        entur_client_name=os.environ.get("EPAPER_ENTUR_CLIENT_NAME") or Config.entur_client_name,
        show_credits=_bool("EPAPER_SHOW_CREDITS", Config.show_credits),
        rotation=_rotation(),
    )


def main() -> None:
    load_dotenv(find_dotenv(usecwd=True))
    logging.basicConfig(
        level=os.environ.get("EPAPER_LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # aioesphomeapi logs every connection at INFO.
    logging.getLogger("aioesphomeapi").setLevel(logging.WARNING)
    try:
        asyncio.run(serve(config_from_env()))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
