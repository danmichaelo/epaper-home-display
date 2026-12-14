"""Entry point: configuration comes from environment variables (see README).

A .env file in the current directory (or a parent) is loaded first; variables
already set in the environment take precedence over it.
"""

import asyncio
import logging
import os

from dotenv import find_dotenv, load_dotenv

from .app import Config, serve


def _optional_float(name: str) -> float | None:
    value = os.environ.get(name)
    return float(value) if value else None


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
