import pytest
from PIL import Image

from epaper_server.frame import (
    FRAME_SIZE,
    HEIGHT,
    WIDTH,
    frame_etag,
    frame_to_image,
    from_panel,
    image_to_frame,
    to_panel,
)


def test_white_image_is_all_zero_bits():
    frame = image_to_frame(Image.new("1", (WIDTH, HEIGHT), 1))
    assert frame == bytes(FRAME_SIZE)


def test_black_pixel_sets_msb_of_first_byte():
    image = Image.new("1", (WIDTH, HEIGHT), 1)
    image.putpixel((0, 0), 0)
    image.putpixel((9, 1), 0)  # row 1, second byte of that row, second-highest bit
    frame = image_to_frame(image)
    assert frame[0] == 0x80
    assert frame[WIDTH // 8 + 1] == 0x40
    assert sum(1 for b in frame if b) == 2


def test_greyscale_is_thresholded():
    image = Image.new("L", (WIDTH, HEIGHT), 200)
    image.putpixel((0, 0), 50)
    frame = image_to_frame(image)
    assert frame[0] == 0x80
    assert frame[1:] == bytes(FRAME_SIZE - 1)


def test_round_trip():
    image = Image.new("1", (WIDTH, HEIGHT), 1)
    image.putpixel((123, 45), 0)
    assert frame_to_image(image_to_frame(image)).tobytes() == image.tobytes()


def test_wrong_size_is_rejected():
    try:
        image_to_frame(Image.new("1", (10, 10)))
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_etag_is_quoted_and_content_based():
    a = frame_etag(bytes(FRAME_SIZE))
    b = frame_etag(b"\x01" + bytes(FRAME_SIZE - 1))
    assert a.startswith('"') and a.endswith('"')
    assert a != b


@pytest.mark.parametrize(
    ("rotation", "panel_xy"),
    [
        # Panel turned clockwise: its bottom-left corner is now the top left.
        (90, (0, HEIGHT - 1)),
        # Panel turned counter-clockwise: its top-right corner is now the top left.
        (270, (WIDTH - 1, 0)),
    ],
)
def test_to_panel_puts_the_portrait_top_left_where_it_ends_up(rotation, panel_xy):
    portrait = Image.new("1", (HEIGHT, WIDTH), 1)
    portrait.putpixel((0, 0), 0)
    panel = to_panel(portrait, rotation)
    assert panel.size == (WIDTH, HEIGHT)
    assert panel.getpixel(panel_xy) == 0
    assert from_panel(panel, rotation).tobytes() == portrait.tobytes()


def test_to_panel_rejects_other_rotations():
    with pytest.raises(ValueError, match="rotation"):
        to_panel(Image.new("1", (HEIGHT, WIDTH), 1), 180)
