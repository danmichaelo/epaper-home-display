"""The wire format shared with the ESP32 component (epd_7in5b_partial).

800x480 pixels, 1 bit per pixel, rows top to bottom, most significant bit =
leftmost pixel, bit set = black. Exactly 48000 bytes, no header.
"""

import hashlib

from PIL import Image

WIDTH = 800
HEIGHT = 480
FRAME_SIZE = WIDTH * HEIGHT // 8

# XOR table: Pillow's mode "1" uses 1 = white, the device uses 1 = black.
_INVERT = bytes(range(255, -1, -1))


def image_to_frame(image: Image.Image) -> bytes:
    """Convert an 800x480 image to the device's frame format.

    Anything that isn't mode "1" is thresholded at 50% grey without dithering,
    so render in pure black and white.
    """
    if image.size != (WIDTH, HEIGHT):
        raise ValueError(f"expected {WIDTH}x{HEIGHT}, got {image.width}x{image.height}")
    mono = image if image.mode == "1" else image.convert("L").convert("1", dither=Image.Dither.NONE)
    return mono.tobytes().translate(_INVERT)


def frame_to_image(frame: bytes) -> Image.Image:
    """Inverse of image_to_frame, for previews."""
    if len(frame) != FRAME_SIZE:
        raise ValueError(f"expected {FRAME_SIZE} bytes, got {len(frame)}")
    return Image.frombytes("1", (WIDTH, HEIGHT), frame.translate(_INVERT))


# How far the panel is turned clockwise from landscape, in degrees.
ROTATIONS = (90, 270)


def to_panel(image: Image.Image, rotation: int) -> Image.Image:
    """Rotate an upright portrait image to the panel's landscape orientation.

    With the panel turned clockwise, the image must turn the other way.
    Pillow's rotate() turns counter-clockwise for positive angles.
    """
    if rotation not in ROTATIONS:
        raise ValueError(f"rotation must be one of {ROTATIONS}, not {rotation}")
    return image.rotate(rotation, expand=True)


def from_panel(image: Image.Image, rotation: int) -> Image.Image:
    """Inverse of to_panel: the panel's image as it looks on the turned panel."""
    if rotation not in ROTATIONS:
        raise ValueError(f"rotation must be one of {ROTATIONS}, not {rotation}")
    return image.rotate(-rotation, expand=True)


def frame_etag(frame: bytes) -> str:
    """A strong HTTP ETag (quoted) for a frame."""
    return '"' + hashlib.sha256(frame).hexdigest()[:20] + '"'
