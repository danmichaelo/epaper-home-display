# Changelog

## 2027.1.1

- New options **Sleep from** and **Sleep to**: show a "Zzz" screen at night,
  without refreshing the panel or fetching data.

## 2027.1.0

- New option **Message entity**: shows the state of a Home Assistant entity,
  like a template sensor, as a large message in place of the departures.

## 2026.12.3

- Python 3.15 (base image `base-python:3.15-alpine3.24`).

## 2026.12.2

- The AppArmor profile now blocks everything the app doesn't need.

## 2026.12.1

- Draft AppArmor profile, in complain mode: it logs what it would block, but
  blocks nothing yet.
- Rotation from the app options works (the Supervisor writes it as a string).
- The display is now named epaper-hall-display; its fetch action is
  esphome.epaper_hall_display_fetch_now.

## 2026.12.0

- First version as a Home Assistant app. The location and time zone come from
  Home Assistant, the settings from the app options, and the display is told
  to fetch new frames through Home Assistant's ESPHome integration.
