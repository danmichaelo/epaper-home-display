from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import aiohttp
import pytest

from epaper_server.app import Config, FrameState, Renderer
from epaper_server.frame import image_to_frame, to_panel
from epaper_server.render import render_sleep
from epaper_server.sleep import SleepHours


@pytest.mark.parametrize(
    ("start", "end", "asleep", "awake"),
    [
        ("23:00", "06:30", ["23:00", "23:59", "00:00", "06:29"], ["22:59", "06:30", "12:00"]),
        ("01:00", "05:00", ["01:00", "04:59"], ["00:59", "05:00", "23:00"]),
    ],
)
def test_sleep_hours(start, end, asleep, awake):
    hours = SleepHours(time.fromisoformat(start), time.fromisoformat(end))
    assert all(time.fromisoformat(t) in hours for t in asleep)
    assert not any(time.fromisoformat(t) in hours for t in awake)


async def test_asleep_shows_one_unchanging_frame_and_reads_nothing():
    now = datetime.now(ZoneInfo(Config.timezone))
    hour = timedelta(hours=1)
    config = Config(sleep=SleepHours((now - hour).time(), (now + hour).time()))
    notified = []

    async def notify():
        notified.append(1)

    async def read_message():
        raise AssertionError("read while asleep")

    state = FrameState()
    async with aiohttp.ClientSession() as session:
        renderer = Renderer(config, state, session, notify, read_message)
        assert await renderer.render_once() is True
        assert await renderer.render_once() is False
    assert notified == [1]
    assert state.frame == image_to_frame(to_panel(render_sleep(), config.rotation))
