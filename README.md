# E-paper home display

A Home Assistant app renders a portrait 480×800 dashboard and pushes it over
WiFi to a **Waveshare e-Paper ESP32 Driver Board** with the **7.5" e-Paper (B)
V3** (black/white/red), which redraws only the parts that changed (black/white
partial refresh). The panel is mounted turned 90°, so the app rotates each
frame to the panel's 800×480.

[![Open your Home Assistant instance and show the add app repository dialog with this repository URL pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fdanmichaelo%2Fepaper-home-display)

```
 epaper_hall_display (HA app)          Home Assistant         ESP32 (ESPHome)
 ┌─────────────────────────┐          ┌──────────────┐       ┌──────────────────────────┐
 │ every minute:           │ 1. action│ ESPHome      │  2.   │ epd_7in5b_partial        │
 │  fetch weather, rain,   │ ───────▶ │ integration  │ ────▶ │  fetch_now               │
 │  departures             │          └──────────────┘       │                          │
 │  render (Pillow)        │                                 │ 3. GET /frame.bin        │
 │  frame changed? notify  │ ◀────────────────────────────── │    (If-None-Match: ETag) │
 │                         │  4. 48000 bytes                 │ 5. diff with shown frame │
 │ :8080 /frame.bin (+ETag)│ ──────────────────────────────▶ │ 6. partial refresh of    │
 │ :8099 preview (ingress) │                                 │    the changed rectangle │
 └─────────────────────────┘                                 └──────────────────────────┘
```

The device also polls `/frame.bin` every 30 s (an unchanged frame costs one
HTTP 304), so it catches up if a `fetch_now` call is missed.

## Layout

| Path | What |
|---|---|
| `repository.yaml` | Makes this repository a Home Assistant app repository |
| `epaper_hall_display/` | The app: Python frame server (render, serve, notify), `config.yaml`, `Dockerfile`, `DOCS.md` |
| `esphome/epaper-hall-display.yaml` | Device config: downloads frames from the app |
| `esphome/components/epd_7in5b_partial/` | ESPHome external component: panel driver with partial refresh + frame download |
| `renovate.json` | [Renovate](https://docs.renovatebot.com/): weekly PRs for the base image, `uv`, the Python packages in `uv.lock`, and the ESPHome version |
| `tools/make_images.py` | Draws the app's `icon.png` and `logo.png`: `uv run --project epaper_hall_display python tools/make_images.py` |

## Setup

### 1. The app

Add this repository in Home Assistant with the button above, or under
**Settings** > **Apps** > **Install app** > ⋮ > **Repositories**, then install
**E-paper hall display**. Home Assistant builds it on the device.
`epaper_hall_display/DOCS.md` (the app's **Documentation** tab) covers the
options.

The top line shows a clock and the current weather (Open-Meteo). At the bottom is
a bar chart of precipitation for the next 90 minutes from MET Norway's radar nowcast, the same
data as yr.no's "next 90 minutes" graph. The nowcast only covers the Nordic area;
elsewhere the graph says "Radar data unavailable". The client caches responses
until MET's `Expires` header and re-requests with `If-Modified-Since`, as their
[terms](https://api.met.no/doc/TermsOfService) require.

The middle shows departures for each configured quay, with
real-time estimates from Entur's Journey Planner API (no key needed): the quay's
icon and short name, then one row per line with the minutes to that line's next
departure and the clock time of the one after, e.g. `[17] 4 min · 18:15`. Departures to different destinations on
the same line are merged, and cancelled departures are struck through.
Departures are fetched on every render, so countdowns follow delays. If the
quays and lines don't fit, the text shrinks; with few lines it grows a little.

### 2. Running the server on your computer

For development, run the same server outside Home Assistant. Requires
[uv](https://docs.astral.sh/uv/).

```sh
cd epaper_hall_display
cp .env.example .env              # then edit
cp quays.example.toml quays.toml  # git-ignored
uv sync
uv run epaper-server
```

Settings are environment variables, read from `.env` (git-ignored) at
startup. Variables set in the shell override the file, e.g.
`EPAPER_LOG_LEVEL=DEBUG uv run epaper-server`. Open http://localhost:8080/ to
see the current frame. With `EPAPER_HA_URL` and `EPAPER_HA_TOKEN` (a
long-lived access token), the server uses Home Assistant's home location and
runs the fetch action like the app does. Point the device's `frame_url` at
your computer to try changes on the real display.

```toml
[[quay]]
id = "NSR:Quay:104050"            # find IDs on https://stoppested.entur.org
name = "Lakkegata skole → Grefsen"
min_minutes = 3                   # hide departures you can't reach in time
mode = "TRAM"                     # or "METRO": a circled T instead of the tram icon
```

Quays show in file order. The server reads `quays.toml` at startup from the
directory it starts in (or `EPAPER_QUAYS_FILE`), so restart it after edits. An
invalid entry stops the server with a message naming the quay. Without the
file there is no departures panel.

| Variable | Default | Meaning |
|---|---|---|
| `EPAPER_PORT` | `8080` | HTTP port |
| `EPAPER_RENDER_INTERVAL` | `60` | Seconds between renders (aligned to the clock) |
| `EPAPER_HA_URL`, `EPAPER_HA_TOKEN` | unset | Home Assistant's URL and a long-lived access token, for the home location, the message and the fetch action |
| `EPAPER_FETCH_ACTION` | unset | Action to run through Home Assistant after a new frame, like `esphome.epaper_hall_display_fetch_now`. Unset = the device polls |
| `EPAPER_MESSAGE_ENTITY` | unset | Home Assistant entity whose state is shown as a large message in place of the departures, like `sensor.hall_message`. Empty state = departures |
| `EPAPER_LATITUDE`, `EPAPER_LONGITUDE` | unset | Location for the weather (Open-Meteo) and the precipitation graph (MET Norway). Unset = Home Assistant's home location, or no weather without Home Assistant |
| `EPAPER_TIMEZONE` | `Europe/Oslo` | Clock time zone, unless it comes from Home Assistant with the location |
| `EPAPER_WEATHER_INTERVAL` | `900` | Seconds between weather requests |
| `EPAPER_SLEEP_FROM`, `EPAPER_SLEEP_TO` | unset | Show a "Zzz" screen between these times, like `23:00` and `06:30`. Unset = never |
| `EPAPER_ROTATION` | `90` | How far the panel is turned clockwise from landscape: `90` or `270`. If the dashboard is upside down, switch to the other |
| `EPAPER_SHOW_CREDITS` | `true` | Credit MET Norway and Entur under the rain graph. Their licences (CC BY 4.0, NLOD) require credit when the display is shared or public; `false` for a private display |
| `EPAPER_QUAYS_FILE` | `quays.toml` | Quays to show departures for (see above). Missing file = no departures panel |
| `EPAPER_ENTUR_CLIENT_NAME` | `private-epaper_experiment` | `ET-Client-Name` header Entur requires, `<company>-<application>` |
| `EPAPER_MET_USER_AGENT` | `epaper-experiment/0.1` | User-Agent for MET Norway. Their terms require contact info, e.g. `epaper-experiment/0.1 you@example.com` |
| `EPAPER_LOG_LEVEL` | `INFO` | Python log level |

Tests: `uv run pytest`. The app image builds with
`docker build -t epaper-hall-display epaper_hall_display`; it reads its
options from `/data/options.json`, as written by the Supervisor.

### 3. Device

```sh
cd esphome
cp secrets.example.yaml secrets.yaml   # WiFi, API key, and frame_url
uvx esphome@2026.11.1 run epaper-hall-display.yaml --device epaper-hall-display.local
uvx esphome@2026.11.1 logs epaper-hall-display.yaml
```

Set `frame_url` in `secrets.yaml` to the app's address as the ESP32 sees it:
Home Assistant's IP address and port 8080, e.g.
`http://192.168.1.10:8080/frame.bin`. For a first flash over USB, use
`--device /dev/cu.<port> --upload_speed 115200`.

To rename the device, change `name:` under `esphome:` and upload over the air
to the old address, e.g. `--device <IP address>`, since nothing answers to the
new name yet. Its fetch action in Home Assistant is named after it,
`esphome.<name>_fetch_now` with `-` as `_`, so update the app's
`fetch_action` too.

Then add the device to Home Assistant's ESPHome integration, so the app can
run its `fetch_now` action. The app log should show `New frame ...` every
minute, and the device log should show `Downloaded frame` followed by
`Partial refresh x=... y=...`.

## Writing your own dashboard

Edit `epaper_hall_display/epaper_server/render.py`. It's a plain function that returns a
Pillow image, so you can iterate in the browser preview without touching the
device. Tips:

- Draw only in black (`0`) and white (`1`) on a mode `"1"` image, with
  `draw.fontmode = "1"` so text has no grey edges.
- Text uses the bundled Inter font (`epaper_server/fonts/`, SIL Open Font
  License). Pillow's built-in font only covers ASCII, so it can't draw æøå.
- `render_dashboard` draws upright in portrait; `app.py` rotates the image
  with `frame.to_panel` before encoding, and `/frame.png` rotates it back.
- Countdowns and the clock both change every minute, and they sit far apart,
  so the per-minute partial refresh spans most of the panel.
- Keep content that changes often (the clock) in a compact area: partial
  refresh time grows with the rectangle that changed.
- Add data sources like `weather.py` and `nowcast.py`: fetch on their own
  interval (or honour the API's cache headers), keep the last good value on
  errors, and render from cached values.

### Frame format

`/frame.bin` is exactly 48000 bytes: 800×480 at 1 bit per pixel, rows top to
bottom, most significant bit = leftmost pixel, **bit set = black**. The
response must include `Content-Length` and should include an `ETag`.
`epaper_hall_display/epaper_server/frame.py` converts Pillow images to this format.

## The display component

`esphome/components/epd_7in5b_partial` ports the partial-refresh sequence from
Waveshare's reference driver (`EPD_7in5b_V2.c`: `Init_Part` +
`Display_Partial`); ESPHome's own driver for this panel only does full
refreshes.

- **Full refresh** (first update, every `full_update_every`-th update, or on
  request): the panel's black/white/red mode with an empty red plane. About
  20–30 s with flashing, but clears ghosting.
- **Partial refresh** (other updates): compares the new frame with what the
  panel shows and refreshes only the bounding rectangle of the changes, using
  the panel's black/white mode. Unchanged frames are skipped.
- **Frame download** (`frame_url`): streams the frame straight into the display
  buffer (no extra RAM), sending the last ETag as `If-None-Match`. A failed
  download leaves the screen as it was.
- The panel deep-sleeps between updates. It forgets its image there, so the
  ESP32 keeps a 48 KB copy of the shown frame and sends it as "old data" for
  each partial refresh. The **ESP32 must stay awake**: run it on USB power.

```yaml
display:
  - platform: epd_7in5b_partial
    frame_url: http://192.168.1.10:8080/frame.bin  # or use lambda:/pages: instead
    http_timeout: 10s
    full_update_every: 20    # 1 full, then 19 partial refreshes
    partial_updates: true    # false = always full refresh (to compare)
    busy_timeout: 45s        # max wait for the panel during a refresh
```

API actions (`api: actions:` in the YAML): `fetch_now` and `full_refresh`. From
a lambda: `id(epd).request_full_update();`.

Board pins: CLK 13, MOSI 14, CS 15, DC 27, RST 26, BUSY 25.

### Known limitations

- Refreshes and downloads block the ESPHome main loop (up to about 30 s for a
  full refresh), so the log may warn that the component took a long time.
- Red is never used.
- HTTP only (no HTTPS); fine on a home LAN.

## When the 7.5" V2 (black/white) panel arrives

ESPHome's built-in `epaper_spi` component (model `waveshare-7.5in-v2`)
supports partial refresh on that panel, but it has no `frame_url`. The
simplest path is to adapt this component for the V2 panel: the frame download,
diffing and server stay the same, and only the panel sequences change. (Using
`epaper_spi` with `online_image` would also work, at the cost of a second
48 KB image buffer and PNG decoding.)
