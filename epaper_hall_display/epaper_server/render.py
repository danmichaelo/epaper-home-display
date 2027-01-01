"""Draws the dashboard. Pure function of its inputs, so it is easy to preview and test."""

import math
from datetime import datetime
from functools import cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .departures import Departure, QuayDepartures, minutes_until
from .frame import HEIGHT, WIDTH
from .nowcast import Nowcast
from .weather import Weather

BLACK = 0
WHITE = 1

GRAPH_MINUTES = 90
GRAPH_STEP_MINUTES = 5
GRAPH_SLOTS = GRAPH_MINUTES // GRAPH_STEP_MINUTES  # 18 bars: now, +5, ..., +85
SCALE_STEPS_MM_H = (1, 2, 5, 10, 20, 50)

DEPARTURES_PER_LINE = 2

# The layout is portrait: the panel is mounted turned 90 degrees, and the
# server rotates the image to the panel's 800x480 before encoding the frame.
PORTRAIT_WIDTH, PORTRAIT_HEIGHT = HEIGHT, WIDTH
MARGIN = 20
HEADER_Y1 = 96  # clock and weather above this line
BANNER_FONT_SIZES = range(72, 27, -4)
GRAPH_Y0 = 650  # rain graph below this line


# Inter (SIL Open Font License, see fonts/Inter-LICENSE.txt). Pillow's built-in
# font only covers ASCII, so it can't draw æ, ø and å in Norwegian stop names.
FONT_PATH = Path(__file__).parent / "fonts" / "Inter-Regular.ttf"


@cache
def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_PATH, size)


def render_dashboard(
    now: datetime,
    weather: Weather | None,
    weather_error: str | None = None,
    nowcast: Nowcast | None = None,
    nowcast_error: str | None = None,
    departures: tuple[QuayDepartures, ...] | None = None,
    departures_error: str | None = None,
    show_credits: bool = True,
    message: str = "",
) -> Image.Image:
    """The dashboard, upright in portrait (480x800)."""
    width, height = PORTRAIT_WIDTH, PORTRAIT_HEIGHT
    image = Image.new("1", (width, height), WHITE)
    draw = ImageDraw.Draw(image)
    draw.fontmode = "1"  # no anti-aliasing: grey edge pixels would turn into noise

    # Header: clock on the left, temperature and conditions on the right.
    draw.text((MARGIN, 10), now.strftime("%H:%M"), font=_font(56), fill=BLACK)
    right = width - MARGIN
    clock_x1 = MARGIN + draw.textlength("00:00", font=_font(56)) + 16
    if weather is not None:
        draw.text((right, 16), f"{weather.temperature_c:.0f}°C", font=_font(44), fill=BLACK, anchor="ra")
        details = f"{weather.description} · {weather.wind_ms:.0f} m/s"
        draw.text(
            (right, 66), _fit(draw, details, _font(18), right - clock_x1), font=_font(18), fill=BLACK, anchor="ra"
        )
    else:
        draw.text((right, 22), "Mangler værdata", font=_font(20), fill=BLACK, anchor="ra")
        if weather_error:
            error = _fit(draw, weather_error, _font(16), right - clock_x1)
            draw.text((right, 52), error, font=_font(16), fill=BLACK, anchor="ra")
    draw.line((MARGIN - 4, HEADER_Y1, right + 4, HEADER_Y1), fill=BLACK, width=2)

    # A message, or else departures, fills the middle. Departures change every
    # minute like the clock and the rain graph, so the per-minute partial
    # refresh spans most of the panel either way.
    if message:
        draw_banner(draw, (MARGIN - 4, HEADER_Y1 + 12, right + 4, GRAPH_Y0 - 12), message)
    elif departures is not None:
        box = (MARGIN, HEADER_Y1 + 12, width - 16, GRAPH_Y0 - 10)
        draw_departures(draw, box, now, departures, departures_error, max_scale=1.25)

    draw.line((MARGIN - 4, GRAPH_Y0, right + 4, GRAPH_Y0), fill=BLACK, width=2)
    draw_precipitation(draw, (12, GRAPH_Y0 + 10, right, height - 8), now, nowcast, nowcast_error, show_credits)

    return image


def render_sleep() -> Image.Image:
    """The night screen: a moon and "Zzz", upright in portrait.

    Always the same image, so the panel isn't refreshed all night, and mostly
    white, so it leaves little ghosting in the morning.
    """
    image = Image.new("1", (PORTRAIT_WIDTH, PORTRAIT_HEIGHT), WHITE)
    draw = ImageDraw.Draw(image)
    draw.fontmode = "1"
    # A crescent: a black disc with a white one cut out of its upper right.
    draw.ellipse((90, 400, 290, 600), fill=BLACK)
    draw.ellipse((150, 375, 330, 555), fill=WHITE)
    # The Zs drift up and to the right, growing.
    for x, baseline, size in ((225, 480, 80), (285, 385, 120), (355, 255, 170)):
        draw.text((x, baseline), "Z" if size == 170 else "z", font=_font(size), fill=BLACK, anchor="ms")
    return image


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, width: float) -> list[str]:
    """Break text between words into lines of at most width pixels; a longer word gets its own line."""
    lines: list[str] = []
    for word in text.split():
        if lines and draw.textlength(f"{lines[-1]} {word}", font=font) <= width:
            lines[-1] += f" {word}"
        else:
            lines.append(word)
    return lines


def draw_banner(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], message: str) -> None:
    """A message in white on black, filling the box, in the largest text that fits.

    What doesn't fit in the smallest size is cut off with an ellipsis.
    """
    x0, y0, x1, y1 = box
    text_w, text_h = x1 - x0 - 48, y1 - y0 - 48
    for size in BANNER_FONT_SIZES:
        font, line_h = _font(size), round(size * 1.3)
        lines = _wrap(draw, message, font, text_w)
        if len(lines) * line_h <= text_h and all(draw.textlength(line, font=font) <= text_w for line in lines):
            break
    else:
        fitting = text_h // line_h
        if len(lines) > fitting:
            lines = [*lines[: fitting - 1], " ".join(lines[fitting - 1 :])]
        lines = [_fit(draw, line, font, text_w) for line in lines]

    draw.rounded_rectangle(box, radius=12, fill=BLACK)
    y = (y0 + y1 - (len(lines) - 1) * line_h) / 2
    for line in lines:
        draw.text(((x0 + x1) / 2, y), line, font=font, fill=WHITE, anchor="mm")
        y += line_h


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
    show_credits: bool = True,
) -> None:
    """Bar chart of precipitation rate (mm/h), one bar per 5 minutes, like yr.no's nowcast.

    With show_credits, the bottom line credits the data sources, which their
    licences require when the display is shared or public.
    """
    x0, y0, x1, y1 = box
    small = _font(18)
    narrow = x1 - x0 < 400
    message_font = _font(20 if narrow else 24)

    # Plot area, leaving room for y labels on the left and x labels below.
    px0, px1 = x0 + 34, x1
    # Plot area: room above for the top y label, below for x labels and credits.
    py0 = y0 + 12
    py1 = y1 - (46 if show_credits else 28)
    slot_w = (px1 - px0) / GRAPH_SLOTS

    def message(text: str) -> None:
        draw.line((px0, py1, px1, py1), fill=BLACK, width=2)
        draw.text(((px0 + px1) / 2, (py0 + py1) / 2), text, font=message_font, fill=BLACK, anchor="mm")

    # Rates per 5-minute slot, by nearest step to now + n*5 min.
    slots: list[float | None] = [None] * GRAPH_SLOTS
    if nowcast is not None:
        for t, rate in nowcast.steps:
            slot = round((t - now).total_seconds() / 60 / GRAPH_STEP_MINUTES)
            if 0 <= slot < GRAPH_SLOTS:
                slots[slot] = rate

    known = [r for r in slots if r is not None]
    if nowcast is None:
        message("Ingen data" + (f": {error[:30]}" if error else ""))
    elif not nowcast.radar_ok or not known:
        message("Mangler radar-data")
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
        # The unit, just above the top grid line at the right.
        draw.text((px1, round(y_for(top)) - 3), "mm/t", font=_font(16), fill=BLACK, anchor="rb")

        # Bars.
        for i, rate in enumerate(slots):
            if not rate:
                continue
            bx0 = px0 + i * slot_w + 2
            bx1 = px0 + (i + 1) * slot_w - 2
            by = min(y_for(rate), py1 - 3)  # any precipitation shows at least 3 px
            draw.rectangle((bx0, by, bx1, py1), fill=BLACK)

        if max(known) == 0:
            draw.text(((px0 + px1) / 2, (py0 + py1) / 2), "Null nedbør", font=message_font, fill=BLACK, anchor="mm")

    # X labels.
    if narrow:
        labels = ((0, "nå"), (45, "+45"), (90, "+90"))
    else:
        labels = ((0, "nå"), (30, "+30"), (60, "+60"), (90, "+90 min"))
    for minutes, label in labels:
        x = px0 + minutes / GRAPH_STEP_MINUTES * slot_w
        draw.line((x, py1, x, py1 + 5), fill=BLACK)
        anchor = "la" if minutes == 0 else ("ra" if minutes == 90 else "ma")
        draw.text((x, py1 + 7), label, font=small, fill=BLACK, anchor=anchor)

    if show_credits:
        credit = "Data: MET Norway (yr.no), Entur (NLOD)"
        if draw.textlength(credit, font=_font(14)) > x1 - x0:
            credit = "MET Norway (yr.no), Entur (NLOD)"
        draw.text((x1, y1), credit, font=_font(14), fill=BLACK, anchor="rd")


def draw_tram_icon(draw: ImageDraw.ImageDraw, x: float, y: float, h: float) -> float:
    """A tram seen from the side, h pixels tall with (x, y) its top left. Returns its width."""
    x, y, h = round(x), round(y), round(h)
    w = round(h * 1.5)
    line = max(1, round(h / 12))
    cx = x + w / 2
    # Pantograph: a bar on top and a zigzag arm down to the roof. Lines are
    # centred on their coordinates, so offset the bar to keep it inside the box.
    top = y + line // 2
    roof = y + round(h * 0.3)
    draw.line((cx - w * 0.16, top, cx + w * 0.08, top), fill=BLACK, width=line)
    draw.line(
        [(cx - w * 0.04, top), (cx + w * 0.08, y + h * 0.16), (cx - w * 0.06, roof)],
        fill=BLACK,
        width=line,
        joint="curve",
    )
    # Body, with a row of windows cut out in white.
    bottom = y + round(h * 0.8)
    draw.rounded_rectangle((x, roof, x + w - 1, bottom), radius=max(2, round(h * 0.14)), fill=BLACK)
    pad = max(2, round(h * 0.12))
    win_top, win_bottom = roof + pad, roof + pad + max(2, round((bottom - roof) * 0.36))
    count = 3
    gap = max(1, round(h * 0.08))
    win_w = (w - 2 * pad - (count - 1) * gap) / count
    for i in range(count):
        wx = x + pad + i * (win_w + gap)
        draw.rectangle((round(wx), win_top, round(wx + win_w) - 1, win_bottom), fill=WHITE)
    # Wheels on a rail.
    r = max(1, round(h * 0.09))
    for wx in (x + w * 0.25, x + w * 0.75):
        draw.ellipse((wx - r, bottom - r, wx + r, bottom + r), fill=BLACK)
    rail_y = y + h - (line + 1) // 2
    draw.line((x, rail_y, x + w - 1, rail_y), fill=BLACK, width=line)
    return w


def draw_metro_icon(draw: ImageDraw.ImageDraw, x: float, y: float, h: float) -> float:
    """A circled "T", the T-bane sign, h pixels tall with (x, y) its top left. Returns its width."""
    x, y, h = round(x), round(y), round(h)
    ring = max(1, round(h / 10))
    draw.ellipse((x, y, x + h - 1, y + h - 1), outline=BLACK, width=ring)
    # The T from rectangles, so it is centred exactly and doesn't depend on the font.
    stroke = max(2, round(h * 0.14))
    bar_w = round(h * 0.52)
    top = y + round(h * 0.26)
    left = x + (h - bar_w) // 2
    draw.rectangle((left, top, left + bar_w - 1, top + stroke - 1), fill=BLACK)
    stem_left = x + (h - stroke) // 2
    draw.rectangle((stem_left, top, stem_left + stroke - 1, y + round(h * 0.76)), fill=BLACK)
    return h


# Icon per quay mode, with its width as a multiple of its height.
MODE_ICONS = {"TRAM": (draw_tram_icon, 1.5), "METRO": (draw_metro_icon, 1.0)}


def _fit(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, width: float) -> str:
    """Shorten text with an ellipsis until it fits in width pixels."""
    if draw.textlength(text, font=font) <= width:
        return text
    while text and draw.textlength(text + "…", font=font) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def departure_label(departure: Departure, now: datetime, first: bool) -> str:
    """Minutes left for a line's first departure ("4 min"), clock time for later ones ("18:15")."""
    if first:
        return f"{minutes_until(departure, now)} min"
    return departure.expected.astimezone(now.tzinfo).strftime("%H:%M")


def draw_departures(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    now: datetime,
    quays: tuple[QuayDepartures, ...],
    error: str | None = None,
    max_scale: float = 1.0,
) -> None:
    """Per quay: its mode icon and short name, then one row per line.

    Each row is a line-number badge, the minutes to that line's next
    departure and the time of the one after, e.g. "[17] 4 min · 18:15". Departures sooner than the quay's
    min_minutes are left out; cancelled ones are struck through. Text is
    scaled to fill the box's height, up to max_scale times the base size.
    """
    x0, y0, x1, y1 = box
    if not quays:
        draw.text((x0, y0), "Mangler data for avganger", font=_font(26), fill=BLACK)
        if error:
            draw.text((x0, y0 + 40), _fit(draw, error, _font(18), x1 - x0), font=_font(18), fill=BLACK)
        return

    lines = [q.by_line(now, DEPARTURES_PER_LINE) for q in quays]
    rows = sum(max(1, len(by_line)) for by_line in lines)

    # Base sizes, scaled to the box: down if the quays and lines don't fit.
    name_h, row_h, gap = 32, 44, 9
    needed = len(quays) * name_h + rows * row_h + (len(quays) - 1) * gap
    scale = min(max_scale, (y1 - y0) / needed)
    name_h, row_h, gap = round(name_h * scale), round(row_h * scale), round(gap * scale)
    name_font = _font(round(25 * scale))
    font = _font(round(36 * scale))
    badge_font = _font(round(32 * scale))
    badge_h = row_h - round(8 * scale)
    icon_h = round(25 * scale)
    # Centre each icon in a slot as wide as the widest one, so names line up.
    slot_w = round(icon_h * max(ratio for _, ratio in MODE_ICONS.values()))
    space = round(12 * scale)

    y = y0
    for quay, by_line in zip(quays, lines, strict=True):
        baseline = y + name_h - round(5 * scale)
        draw_icon, ratio = MODE_ICONS[quay.mode]
        draw_icon(draw, x0 + (slot_w - round(icon_h * ratio)) / 2, baseline - icon_h, icon_h)
        name_x = x0 + slot_w + space
        draw.text(
            (name_x, baseline), _fit(draw, quay.name, name_font, x1 - name_x), font=name_font, fill=BLACK, anchor="ls"
        )
        y += name_h

        if not by_line:
            draw.text((x0, y + row_h / 2), "Ingen avganger", font=name_font, fill=BLACK, anchor="lm")
            y += row_h
        for line, departures in by_line:
            mid = y + row_h / 2
            # Line number in white on black, like the signs on the trams.
            badge_w = max(draw.textlength(line, font=badge_font) + 0.56 * badge_h, badge_h * 1.25)
            draw.rounded_rectangle(
                (x0, mid - badge_h / 2, x0 + badge_w, mid + badge_h / 2), radius=round(badge_h * 0.18), fill=BLACK
            )
            draw.text((x0 + badge_w / 2, mid), line, font=badge_font, fill=WHITE, anchor="mm")
            x = x0 + badge_w + space
            for i, dep in enumerate(departures):
                if i:
                    draw.text((x, mid), " · ", font=font, fill=BLACK, anchor="lm")
                    x += draw.textlength(" · ", font=font)
                text = departure_label(dep, now, first=i == 0)
                width = draw.textlength(text, font=font)
                draw.text((x, mid), text, font=font, fill=BLACK, anchor="lm")
                if dep.cancelled:
                    draw.line((x, mid, x + width, mid), fill=BLACK, width=3)
                x += width
            y += row_h
        y += gap
