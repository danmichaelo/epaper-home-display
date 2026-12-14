"""Draws the dashboard. Pure function of its inputs, so it is easy to preview and test."""

from datetime import datetime

from PIL import Image, ImageDraw, ImageFont

from .frame import HEIGHT, WIDTH
from .weather import Weather

BLACK = 0
WHITE = 1


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    # Pillow's bundled default font is scalable (Pillow >= 10.1). Swap in a TTF
    # with ImageFont.truetype("path/to/font.ttf", size) for a nicer look.
    return ImageFont.load_default(size=size)


def render_dashboard(now: datetime, weather: Weather | None, weather_error: str | None = None) -> Image.Image:
    image = Image.new("1", (WIDTH, HEIGHT), WHITE)
    draw = ImageDraw.Draw(image)
    draw.fontmode = "1"  # no anti-aliasing: grey edge pixels would turn into noise

    # Clock: changes every minute, so only this area gets a partial refresh.
    draw.text((40, 30), now.strftime("%H:%M"), font=_font(160), fill=BLACK)
    draw.text((44, 210), now.strftime("%A %d %B %Y"), font=_font(36), fill=BLACK)

    draw.line((40, 280, WIDTH - 40, 280), fill=BLACK, width=3)

    # Weather.
    if weather is not None:
        draw.text((40, 305), f"{weather.temperature_c:.0f}°C", font=_font(96), fill=BLACK)
        draw.text((330, 315), weather.description, font=_font(40), fill=BLACK)
        draw.text((330, 370), f"Wind {weather.wind_ms:.0f} m/s", font=_font(32), fill=BLACK)
    else:
        draw.text((40, 320), "Weather unavailable", font=_font(40), fill=BLACK)
    if weather_error:
        draw.text((40, 430), f"(weather: {weather_error[:60]})", font=_font(20), fill=BLACK)

    return image
