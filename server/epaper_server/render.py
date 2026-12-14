"""Draws the dashboard. Pure function of its inputs, so it is easy to preview and test."""

import math
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont

from .frame import HEIGHT, WIDTH
from .nowcast import Nowcast
from .weather import Weather

BLACK = 0
WHITE = 1

GRAPH_MINUTES = 90
GRAPH_STEP_MINUTES = 5
GRAPH_SLOTS = GRAPH_MINUTES // GRAPH_STEP_MINUTES  # 18 bars: now, +5, ..., +85
SCALE_STEPS_MM_H = (1, 2, 5, 10, 20, 50)


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    # Pillow's bundled default font is scalable (Pillow >= 10.1). Swap in a TTF
    # with ImageFont.truetype("path/to/font.ttf", size) for a nicer look.
    return ImageFont.load_default(size=size)


def render_dashboard(
    now: datetime,
    weather: Weather | None,
    weather_error: str | None = None,
    nowcast: Nowcast | None = None,
    nowcast_error: str | None = None,
) -> Image.Image:
    image = Image.new("1", (WIDTH, HEIGHT), WHITE)
    draw = ImageDraw.Draw(image)
    draw.fontmode = "1"  # no anti-aliasing: grey edge pixels would turn into noise

    # Clock: changes every minute, so only this area gets a partial refresh.
    draw.text((40, 30), now.strftime("%H:%M"), font=_font(160), fill=BLACK)
    draw.text((44, 210), now.strftime("%A %d %B %Y"), font=_font(36), fill=BLACK)

    draw.line((40, 280, WIDTH - 40, 280), fill=BLACK, width=3)

    # Weather (left column).
    if weather is not None:
        draw.text((40, 300), f"{weather.temperature_c:.0f}°C", font=_font(96), fill=BLACK)
        draw.text((44, 405), weather.description, font=_font(28), fill=BLACK)
        draw.text((44, 440), f"Wind {weather.wind_ms:.0f} m/s", font=_font(24), fill=BLACK)
    else:
        draw.text((40, 320), "Weather", font=_font(36), fill=BLACK)
        draw.text((40, 360), "unavailable", font=_font(36), fill=BLACK)
        if weather_error:
            draw.text((40, 410), weather_error[:28], font=_font(18), fill=BLACK)

    # Precipitation next 90 minutes (right).
    draw_precipitation(draw, (330, 296, WIDTH - 30, HEIGHT - 10), now, nowcast, nowcast_error)

    return image


def _scale_max(rates: list[float]) -> float:
    peak = max(rates, default=0.0)
    return next((s for s in SCALE_STEPS_MM_H if s >= peak), math.ceil(peak))


def _dotted_hline(draw: ImageDraw.ImageDraw, x0: int, x1: int, y: int) -> None:
    for x in range(x0, x1, 4):
        draw.point((x, y), fill=BLACK)


def draw_precipitation(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    now: datetime,
    nowcast: Nowcast | None,
    error: str | None = None,
) -> None:
    """Bar chart of precipitation rate (mm/h), one bar per 5 minutes, like yr.no's nowcast."""
    x0, y0, x1, y1 = box
    small = _font(18)
    draw.text((x0, y0), "Precipitation next 90 min (mm/h)", font=_font(22), fill=BLACK)

    # Plot area, leaving room for y labels on the left and x labels below.
    px0, px1 = x0 + 34, x1
    py0, py1 = y0 + 36, y1 - 46  # below: x labels, then the attribution line
    slot_w = (px1 - px0) / GRAPH_SLOTS

    def message(text: str) -> None:
        draw.line((px0, py1, px1, py1), fill=BLACK, width=2)
        draw.text(((px0 + px1) / 2, (py0 + py1) / 2), text, font=_font(24), fill=BLACK, anchor="mm")

    # Rates per 5-minute slot, by nearest step to now + n*5 min.
    slots: list[float | None] = [None] * GRAPH_SLOTS
    if nowcast is not None:
        for t, rate in nowcast.steps:
            slot = round((t - now).total_seconds() / 60 / GRAPH_STEP_MINUTES)
            if 0 <= slot < GRAPH_SLOTS:
                slots[slot] = rate

    known = [r for r in slots if r is not None]
    if nowcast is None:
        message("No data" + (f": {error[:30]}" if error else ""))
    elif not nowcast.radar_ok or not known:
        message("Radar data unavailable")
    else:
        top = _scale_max(known)
        height = py1 - py0

        def y_for(rate: float) -> float:
            return py1 - min(rate, top) / top * height

        # Grid and y labels.
        for level in (top, top / 2):
            y = round(y_for(level))
            _dotted_hline(draw, px0, px1, y)
            label = f"{level:g}"
            draw.text((px0 - 6, y), label, font=small, fill=BLACK, anchor="rm")
        draw.line((px0, py1, px1, py1), fill=BLACK, width=2)

        # Bars.
        for i, rate in enumerate(slots):
            if not rate:
                continue
            bx0 = px0 + i * slot_w + 2
            bx1 = px0 + (i + 1) * slot_w - 2
            by = min(y_for(rate), py1 - 3)  # any precipitation shows at least 3 px
            draw.rectangle((bx0, by, bx1, py1), fill=BLACK)

        if max(known) == 0:
            draw.text(((px0 + px1) / 2, (py0 + py1) / 2), "No precipitation", font=_font(24), fill=BLACK, anchor="mm")

    # X labels: now, +30, +60, +90 minutes.
    for minutes, label in ((0, "now"), (30, "+30"), (60, "+60"), (90, "+90 min")):
        x = px0 + minutes / GRAPH_STEP_MINUTES * slot_w
        draw.line((x, py1, x, py1 + 5), fill=BLACK)
        anchor = "la" if minutes == 0 else ("ra" if minutes == 90 else "ma")
        draw.text((x, py1 + 7), label, font=small, fill=BLACK, anchor=anchor)

    draw.text((x1, y1), "Data: MET Norway (yr.no)", font=_font(14), fill=BLACK, anchor="rd")
