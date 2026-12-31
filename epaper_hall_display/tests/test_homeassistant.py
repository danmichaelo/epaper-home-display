import aiohttp
import pytest
from aiohttp import web

from epaper_server.homeassistant import HomeAssistant, Location


@pytest.fixture
async def fake_ha(aiohttp_server):
    """A Home Assistant REST API with one ESPHome action; records the requests."""
    seen = {"calls": [], "auth": set(), "config_failures": 0}

    async def config(request):
        seen["auth"].add(request.headers.get("Authorization"))
        if seen["config_failures"]:
            seen["config_failures"] -= 1
            return web.Response(status=502)
        return web.json_response({"latitude": 59.9241, "longitude": 10.7752, "time_zone": "Europe/Oslo"})

    async def service(request):
        seen["auth"].add(request.headers.get("Authorization"))
        domain, name = request.match_info["domain"], request.match_info["name"]
        if (domain, name) != ("esphome", "hall_fetch_now"):
            return web.json_response({"message": "Service not found"}, status=400)
        seen["calls"].append(f"{domain}.{name}")
        return web.json_response([])

    app = web.Application()
    app.router.add_get("/api/config", config)
    app.router.add_post("/api/services/{domain}/{name}", service)
    server = await aiohttp_server(app)
    async with aiohttp.ClientSession() as session:
        yield HomeAssistant(session, str(server.make_url("/")), "secret-token"), seen


async def test_location(fake_ha):
    ha, seen = fake_ha
    assert await ha.location() == Location(59.9241, 10.7752, "Europe/Oslo")
    assert seen["auth"] == {"Bearer secret-token"}


async def test_wait_for_location_retries_until_home_assistant_answers(fake_ha):
    ha, seen = fake_ha
    seen["config_failures"] = 2
    assert (await ha.wait_for_location(first_delay=0)).timezone == "Europe/Oslo"
    assert seen["config_failures"] == 0


async def test_call_action(fake_ha):
    ha, seen = fake_ha
    await ha.call_action("esphome.hall_fetch_now")
    assert seen["calls"] == ["esphome.hall_fetch_now"]
    assert seen["auth"] == {"Bearer secret-token"}


async def test_call_unknown_action(fake_ha):
    ha, _seen = fake_ha
    with pytest.raises(LookupError, match="esphome.other_fetch_now"):
        await ha.call_action("esphome.other_fetch_now")


@pytest.mark.parametrize("action", ["fetch_now", "esphome.Fetch", "esphome.a.b", "../api.x"])
async def test_call_action_rejects_malformed_names(fake_ha, action):
    ha, seen = fake_ha
    with pytest.raises(ValueError, match="domain.name"):
        await ha.call_action(action)
    assert seen["calls"] == []
