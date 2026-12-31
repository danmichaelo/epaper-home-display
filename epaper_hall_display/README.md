# E-paper hall display

Renders a portrait dashboard for a Waveshare 7.5" e-paper display on an ESP32
running ESPHome: the time, the weather, rain for the next 90 minutes from MET
Norway's radar, and real-time departures from Entur.

The display downloads the image from the app and redraws only what changed.
The firmware is in the [`esphome`](https://github.com/danmichaelo/epaper-home-display/tree/main/esphome)
folder of the repository. See the Documentation tab for the setup.
