# E-paper hall display

The app renders the dashboard once a minute and serves it to the display on
port 8080. When the image changes, it runs an ESPHome action through Home
Assistant, so the display fetches it right away. The display also checks for
a new image every 30 seconds, so it catches up if it misses one.

## Setup

1. Flash the display with `esphome/epaper-hall-display.yaml` from the
   [repository](https://github.com/danmichaelo/epaper-home-display), and set
   `frame_url` in its `secrets.yaml` to Home Assistant's address and port 8080,
   like `http://192.168.1.10:8080/frame.bin`.
2. Add the display to Home Assistant's ESPHome integration, if it isn't
   already. Then check under **Developer tools** > **Actions** that the action
   `esphome.epaper_hall_display_fetch_now` exists. The name comes from the
   device's `name` in ESPHome; if you renamed the device, use its name in the
   **Fetch action** option.
3. Add your stops under **Quays** in the app's **Configuration** tab, and
   start the app.

Select **Open Web UI** to see the current image, the way it looks on the
display.

## Location and time zone

The weather, the rain graph and the clock use the home location and time zone
from **Settings** > **System** > **General**. The app reads them when it
starts, so restart it after you change them. The location is sent to MET
Norway and Open-Meteo, rounded to about 10 metres.

## Options

### Fetch action

The action to run after each new image, like
`esphome.epaper_hall_display_fetch_now`. Leave it empty to let the display pick
up new images when it checks, up to 30 seconds later.

### Message entity

An entity whose state is shown as a large message in place of the departures,
like `sensor.hall_message`. The departures show when the state is empty,
`unknown` or `unavailable`. The app reads it once a minute, so a change can take
a minute to show. The longer the message, the smaller the letters.

For example, a template sensor helper that shows a message while a switch is on:

```jinja
{{ 'Internett er slått av' if is_state('switch.block_internet', 'on') else '' }}
```

### Sleep from and Sleep to

When to show a "Zzz" screen instead of the dashboard, like `23:00` to `06:30`.
The image stays the same all night, so the panel isn't refreshed, and the app
fetches no data. A message from **Message entity** doesn't show either. Leave
both empty to never sleep.

### Rotation

How far the panel is turned clockwise from landscape: `90` or `270`. If the
dashboard is upside down, choose the other.

### Show data credits

Credits MET Norway (CC BY 4.0) and Entur (NLOD) under the rain graph. Their
licences require credit when the display is shared or public; for a display
in a private home, you can turn it off.

### MET Norway User-Agent

MET Norway's [terms](https://api.met.no/doc/TermsOfService) ask clients to
identify themselves with contact information, like
`epaper-hall-display you@example.com`. Without it, the app sends a generic
name.

### Entur client name

The `ET-Client-Name` header Entur asks for. The default,
`private-epaper_experiment`, is fine for personal use.

### Quays

One entry per platform, shown in this order:

```yaml
- id: "NSR:Quay:104050"
  name: "Lakkegata → Carl Berner"
  min_minutes: 3
- id: "NSR:Quay:11026"
  name: "Carl Berner → Storo"
  min_minutes: 12
  mode: METRO
```

- `id`: the platform's ID, from [stoppested.entur.org](https://stoppested.entur.org).
  A stop has one platform per direction, so pick the one you travel from.
- `name`: the short name shown above its departures.
- `min_minutes` (optional): hide departures sooner than this, like the time it
  takes to walk there.
- `mode` (optional): `TRAM` (the default) shows a tram, `METRO` a circled T.

## Access to Home Assistant

The app uses Home Assistant's API to read the home location and the message, and
to run the fetch action. Home Assistant only offers this access in full, so the
app could do anything an administrator can. It reads `/api/config` and the one
entity in **Message entity**, and calls the one action in **Fetch action**,
nothing else.

## Network

| Port | Used for |
| --- | --- |
| 8080 | `/frame.bin` for the display, and `/healthz` for the watchdog. No login: it only serves the image. |
| 8099 | The preview, through Home Assistant only (**Open Web UI**). |

If port 8080 is taken on your host, change it in the **Network** section of
the **Configuration** tab, and change `frame_url` on the display to match.
