"""Draws the app's icon and logo: a small portrait e-paper display showing the dashboard.

Run from the repository root, with Pillow from the app's environment:

    uv run --project epaper_hall_display python tools/make_images.py [--preview preview.png]

It writes epaper_hall_display/icon.png (128x128, for the app store) and
logo.png (250x100, the display and the app's name, for the app page). With
--preview, it also writes both on light and dark backgrounds, to check them.
"""

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONT = ROOT / "epaper_hall_display/epaper_server/fonts/Inter-Regular.ttf"
ICON = ROOT / "epaper_hall_display/icon.png"
LOGO = ROOT / "epaper_hall_display/logo.png"

parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument("--preview", type=Path, help="also write a preview sheet here")
args = parser.parse_args()

S = 512  # drawn at 4x, scaled down to 128
INK = (28, 28, 28, 255)
PAPER = (236, 235, 228, 255)
BEZEL = (52, 54, 58, 255)
EDGE = (110, 112, 118, 255)
# The logo's text: a mid grey, readable on both light and dark backgrounds.
TEXT = (128, 131, 137, 255)


def font(size):
    return ImageFont.truetype(FONT, size)


img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# The display: portrait, a dark frame with a lighter edge (visible on dark backgrounds).
x0, y0, x1, y1 = 86, 14, 426, 498
d.rounded_rectangle((x0, y0, x1, y1), radius=40, fill=EDGE)
d.rounded_rectangle((x0 + 6, y0 + 6, x1 - 6, y1 - 6), radius=35, fill=BEZEL)
sx0, sy0, sx1, sy1 = x0 + 30, y0 + 30, x1 - 30, y1 - 30
d.rounded_rectangle((sx0, sy0, sx1, sy1), radius=8, fill=PAPER)

# Header: the clock, and the temperature.
pad = 18
d.text((sx0 + pad, sy0 + 14), "15:22", font=font(66), fill=INK)
d.text((sx1 - pad, sy0 + 26), "1°", font=font(44), fill=INK, anchor="ra")
d.line((sx0 + 12, sy0 + 104, sx1 - 12, sy0 + 104), fill=INK, width=5)

# Departures: line badges, each followed by its minutes as a text-like bar.
row_y = sy0 + 120
for line, length in (("17", 0.78), ("5", 0.62), ("12", 0.7)):
    bh = 50
    bw = 70
    d.rounded_rectangle((sx0 + pad, row_y, sx0 + pad + bw, row_y + bh), radius=10, fill=INK)
    d.text((sx0 + pad + bw / 2, row_y + bh / 2 + 1), line, font=font(40), fill=PAPER, anchor="mm")
    tx0 = sx0 + pad + bw + 16
    tx1 = tx0 + (sx1 - pad - tx0) * length
    d.rounded_rectangle((tx0, row_y + 13, tx1, row_y + bh - 13), radius=14, fill=INK)
    row_y += bh + 14

# Rain for the next 90 minutes.
d.line((sx0 + 12, row_y + 4, sx1 - 12, row_y + 4), fill=INK, width=5)
base = sy1 - 18
bars = (0.55, 0.8, 1.0, 0.85, 0.6, 0.4, 0.25, 0.15)
slot = (sx1 - sx0 - 2 * pad) / len(bars)
top = row_y + 20
for i, h in enumerate(bars):
    bx0 = sx0 + pad + i * slot + 4
    d.rectangle((bx0, base - (base - top) * h, bx0 + slot - 8, base), fill=INK)
d.line((sx0 + pad, base + 2, sx1 - pad, base + 2), fill=INK, width=4)

icon = img.resize((128, 128), Image.Resampling.LANCZOS)
icon.save(ICON, optimize=True)
print(f"Wrote {ICON.relative_to(ROOT)}")

# The logo, also drawn at 4x: the display on the left, the name on the right.
LW, LH = 1000, 400
big = Image.new("RGBA", (LW, LH), (0, 0, 0, 0))
display = img.crop((x0, y0, x1 + 1, y1 + 1))
dh = LH - 16
display = display.resize((round(display.width * dh / display.height), dh), Image.Resampling.LANCZOS)
big.alpha_composite(display, (8, 8))
ld = ImageDraw.Draw(big)
tx = 8 + display.width + 44
ld.text((tx, LH / 2 - 16), "E-paper", font=font(104), fill=TEXT, anchor="ls")
ld.text((tx, LH / 2 + 26), "hall display", font=font(104), fill=TEXT, anchor="lt")
logo = big.resize((LW // 4, LH // 4), Image.Resampling.LANCZOS)
logo.save(LOGO, optimize=True)
print(f"Wrote {LOGO.relative_to(ROOT)}")

if args.preview is None:
    raise SystemExit

# Preview: icon and logo at 1x and 2x, on a light and a dark background.
images = [icon, icon.resize((256, 256), Image.Resampling.NEAREST)]
images += [logo, logo.resize((500, 200), Image.Resampling.NEAREST)]
half_w = sum(im.width for im in images) + 10 * (len(images) + 1)
height = max(im.height for im in images) + 20
sheet = Image.new("RGBA", (2 * half_w, height), (255, 255, 255, 255))
sheet.paste(Image.new("RGBA", (half_w, height), (17, 17, 17, 255)), (half_w, 0))
for half in range(2):
    x = half * half_w + 10
    for im in images:
        sheet.alpha_composite(im, (x, (height - im.height) // 2))
        x += im.width + 10
sheet.convert("RGB").save(args.preview)
print(f"Wrote {args.preview}")
