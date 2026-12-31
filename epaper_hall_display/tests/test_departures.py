import dataclasses
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import aiohttp
import pytest
from aiohttp import web
from PIL import Image, ImageDraw, ImageOps

from epaper_server.departures import (
    Departure,
    QuayDepartures,
    QuaySpec,
    fetch_departures,
    load_quays,
    minutes_until,
    parse_departures,
    parse_quays,
)
from epaper_server.render import (
    MODE_ICONS,
    departure_label,
    draw_departures,
    draw_metro_icon,
    draw_tram_icon,
    render_dashboard,
)

SAMPLE = json.loads((Path(__file__).parent / "data" / "departures.json").read_text())
OSLO = ZoneInfo("Europe/Oslo")
NOW = datetime(2026, 12, 14, 17, 10, 0, tzinfo=OSLO)  # first sample departure: 17:15:44
QUAY = QuaySpec("NSR:Quay:104050", "Grefsen")


def test_load_quays(tmp_path):
    path = tmp_path / "quays.toml"
    path.write_text(
        """
[[quay]]
id = "NSR:Quay:1"
name = " Grefsen "
min_minutes = 3

[[quay]]
id = "NSR:Quay:2"
name = "Sentrum"
mode = "metro"
"""
    )
    assert load_quays(path) == (
        QuaySpec("NSR:Quay:1", "Grefsen", 3, "TRAM"),
        QuaySpec("NSR:Quay:2", "Sentrum", 0, "METRO"),
    )


def test_load_quays_empty_file(tmp_path):
    path = tmp_path / "quays.toml"
    path.write_text("")
    assert load_quays(path) == ()


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ('id = "NSR:StopPlace:1"\nname = "A"', "quay ID"),
        ('id = "NSR:Quay:1"', "name is required"),
        ('id = "NSR:Quay:1"\nname = "A"\nmin_minutes = -1', "min_minutes"),
        ('id = "NSR:Quay:1"\nname = "A"\nmin_minutes = "3"', "min_minutes"),
        ('id = "NSR:Quay:1"\nname = "A"\nmin_minute = 3', "unknown keys"),
        ('id = "NSR:Quay:1"\nname = "A"\nmode = "BUS"', "mode must be one of"),
    ],
)
def test_load_quays_rejects_invalid_entries(tmp_path, entry, message):
    path = tmp_path / "quays.toml"
    path.write_text(f"[[quay]]\n{entry}\n")
    with pytest.raises(ValueError, match=message):
        load_quays(path)


def test_example_file_is_valid():
    assert load_quays(Path(__file__).parent.parent / "quays.example.toml")


def test_parse_sample():
    (quay,) = parse_departures(SAMPLE, (QUAY,))
    assert quay.name == "Grefsen"
    assert len(quay.departures) == 3
    first = quay.departures[0]
    assert (first.line, first.destination, first.realtime, first.cancelled) == ("17", "Sinsen-Grefsen st.", True, False)
    assert first.expected == datetime(2026, 12, 14, 17, 15, 44, tzinfo=OSLO)


def test_parse_keeps_configured_order_and_skips_unknown_quays():
    specs = (QuaySpec("NSR:Quay:999", "Gone"), QuaySpec("NSR:Quay:104050", "Mot Grefsen", 4))
    payload = json.loads(json.dumps(SAMPLE))
    payload["data"]["quays"].append(None)  # Entur returns null for unknown IDs
    (quay,) = parse_departures(payload, specs)
    assert (quay.name, quay.min_minutes) == ("Mot Grefsen", 4)


def test_parse_raises_on_graphql_errors():
    with pytest.raises(ValueError, match="bad"):
        parse_departures({"errors": [{"message": "bad query"}], "data": None}, (QUAY,))


async def test_fetch_sends_client_name_and_quay_ids(aiohttp_server):
    seen = {}

    async def handler(request: web.Request) -> web.Response:
        seen["client"] = request.headers.get("ET-Client-Name")
        seen["variables"] = (await request.json())["variables"]
        return web.json_response(SAMPLE)

    app = web.Application()
    app.router.add_post("/graphql", handler)
    server = await aiohttp_server(app)
    async with aiohttp.ClientSession() as session:
        result = await fetch_departures(session, (QUAY,), "test-client", url=str(server.make_url("/graphql")))

    assert seen["client"] == "test-client"
    assert seen["variables"]["ids"] == ["NSR:Quay:104050"]
    assert result[0].departures


def _dep(minutes: float, cancelled: bool = False) -> Departure:
    t = NOW + timedelta(minutes=minutes)
    return Departure("17", "Sinsen-Grefsen st.", t, t, True, cancelled)


def test_minutes_until_rounds_down():
    assert minutes_until(_dep(0.5), NOW) == 0
    assert minutes_until(_dep(5.7), NOW) == 5
    assert minutes_until(_dep(-0.5), NOW) == -1


def test_by_line_skips_departed():
    quay = QuayDepartures("q", "Q", tuple(_dep(m) for m in (-2, 0.5, 4, 9)))
    ((line, deps),) = quay.by_line(NOW, 2)
    assert (line, [minutes_until(d, NOW) for d in deps]) == ("17", [0, 4])


def _pixels(quays, error=None) -> bytes:
    image = Image.new("1", (400, 250), 1)
    draw_departures(ImageDraw.Draw(image), (0, 0, 400, 250), NOW, quays, error)
    return image.tobytes()


def test_draw_handles_one_to_many_quays_and_errors():
    quay = parse_departures(SAMPLE, (QUAY,))[0]
    empty = QuayDepartures("q", "Q", ())
    mixed = QuayDepartures("m", "M", (_dep(2), dataclasses.replace(_dep(5, cancelled=True), line="18"), _dep(9)))
    renders = {
        _pixels((quay,)),
        _pixels((quay, empty)),
        _pixels((quay, mixed)),
        _pixels((quay,) * 6),
        _pixels((), "timeout"),
    }
    assert len(renders) == 5


def test_dashboard_with_departures_is_black_and_white():
    quays = parse_departures(SAMPLE, (QUAY,))
    image = render_dashboard(NOW, None, None, None, None, quays, None)
    assert len(image.getcolors()) == 2


@pytest.mark.parametrize("draw_icon", [draw_tram_icon, draw_metro_icon])
@pytest.mark.parametrize("height", [12, 26, 64])
def test_icons_stay_inside_their_box(draw_icon, height):
    image = Image.new("1", (100, 100), 1)
    width = draw_icon(ImageDraw.Draw(image), 10, 10, height)
    ratio = next(r for fn, r in MODE_ICONS.values() if fn is draw_icon)
    assert width == round(height * ratio)  # the layout relies on this ratio
    bbox = ImageOps.invert(image.convert("L")).getbbox()  # bounding box of black pixels
    assert bbox is not None
    assert bbox[0] >= 10 and bbox[1] >= 10
    assert bbox[2] <= 10 + width + 1 and bbox[3] <= 10 + height + 1


def test_by_line_takes_the_next_departures_of_each_line():
    def dep(line, minutes, destination="x"):
        t = NOW + timedelta(minutes=minutes)
        return Departure(line, destination, t, t, True, False)

    quay = QuayDepartures(
        "q",
        "Schous",
        (
            dep("12", 2),  # sooner than min_minutes
            dep("18", 9),
            dep("12", 6),
            dep("15", 11),
            dep("12", 14),
            dep("12", 22),  # third line-12 departure: left out
            dep("18", 16, "other destination"),  # merged with line 18
        ),
        min_minutes=4,
    )
    result = quay.by_line(NOW, 2)
    assert [(line, [minutes_until(d, NOW) for d in deps]) for line, deps in result] == [
        ("12", [6, 14]),
        ("18", [9, 16]),
        ("15", [11]),
    ]


async def test_fetch_asks_entur_to_cap_departures_per_line(aiohttp_server):
    seen = {}

    async def handler(request: web.Request) -> web.Response:
        seen.update(await request.json())
        return web.json_response(SAMPLE)

    app = web.Application()
    app.router.add_post("/graphql", handler)
    server = await aiohttp_server(app)
    async with aiohttp.ClientSession() as session:
        await fetch_departures(session, (QUAY,), "test-client", url=str(server.make_url("/graphql")))
    assert seen["variables"]["perLine"] >= 2
    assert "numberOfDeparturesPerLineAndDestinationDisplay: $perLine" in seen["query"]


def test_departure_label_minutes_then_clock_time():
    utc_departure = _dep(16)  # 17:26 in Oslo
    utc_departure = dataclasses.replace(utc_departure, expected=utc_departure.expected.astimezone(ZoneInfo("UTC")))
    assert departure_label(_dep(4.5), NOW, first=True) == "4 min"
    assert departure_label(utc_departure, NOW, first=False) == "17:26"  # shown in local time


def test_parse_quays_rejects_entries_that_are_not_tables():
    with pytest.raises(ValueError, match="options: quay #1: expected a table"):
        parse_quays(["NSR:Quay:104050"], "options")
