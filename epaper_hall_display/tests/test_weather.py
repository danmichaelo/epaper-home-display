import aiohttp
from aiohttp import web

from epaper_server.weather import Weather, fetch_weather


async def test_fetch_weather_sends_rounded_coordinates(aiohttp_server):
    seen = {}

    async def forecast(request):
        seen.update(request.query)
        return web.json_response({"current": {"temperature_2m": -2.2, "wind_speed_10m": 1.9, "weather_code": 71}})

    app = web.Application()
    app.router.add_get("/v1/forecast", forecast)
    server = await aiohttp_server(app)
    async with aiohttp.ClientSession() as session:
        weather = await fetch_weather(session, 59.923456789, 10.775212345, str(server.make_url("/v1/forecast")))
    assert weather == Weather(-2.2, 1.9, "Lett snø")
    assert (seen["latitude"], seen["longitude"]) == ("59.9235", "10.7752")
