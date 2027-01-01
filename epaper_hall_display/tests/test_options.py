import json
from datetime import time

import pytest

from epaper_server.departures import QuaySpec
from epaper_server.options import config_from_options
from epaper_server.sleep import SleepHours

# As the Supervisor writes them: list(...) options are strings.
OPTIONS = {
    "fetch_action": "esphome.epaper_hall_display_fetch_now",
    "message_entity": "sensor.hall_message",
    "sleep_from": "23:00",
    "sleep_to": "06:30",
    "rotation": "270",
    "show_credits": False,
    "quays": [
        {"id": "NSR:Quay:104050", "name": "Lakkegata", "min_minutes": 3},
        {"id": "NSR:Quay:11026", "name": "Carl Berner", "min_minutes": 12, "mode": "METRO"},
    ],
}


def _write(tmp_path, options):
    path = tmp_path / "options.json"
    path.write_text(json.dumps(options))
    return path


def test_config_from_options(tmp_path):
    config = config_from_options(_write(tmp_path, OPTIONS), {"SUPERVISOR_TOKEN": "tok"})
    assert config.rotation == 270
    assert config.show_credits is False
    assert config.fetch_action == "esphome.epaper_hall_display_fetch_now"
    assert config.message_entity == "sensor.hall_message"
    assert config.sleep == SleepHours(time(23, 0), time(6, 30))
    assert config.quays == (
        QuaySpec("NSR:Quay:104050", "Lakkegata", 3, "TRAM"),
        QuaySpec("NSR:Quay:11026", "Carl Berner", 12, "METRO"),
    )
    # Home Assistant through the Supervisor; the location comes from there.
    assert (config.ha_url, config.ha_token) == ("http://supervisor/core", "tok")
    assert config.latitude is None
    assert config.longitude is None
    # The preview goes through ingress only.
    assert (config.port, config.ingress_port) == (8080, 8099)


def test_optional_options_left_out(tmp_path):
    # The Supervisor leaves unset optional options out of options.json.
    config = config_from_options(_write(tmp_path, {"rotation": "90", "show_credits": True, "quays": []}), {})
    assert config.fetch_action is None
    assert config.message_entity is None
    assert config.sleep is None
    assert config.quays == ()
    assert config.met_user_agent.startswith("epaper")
    assert config.entur_client_name.startswith("private-")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"rotation": "180"}, "rotation"),
        ({"fetch_action": "fetch_now"}, "fetch_action"),
        ({"message_entity": "hall_message"}, "message_entity"),
        ({"sleep_to": ""}, "sleep_from/sleep_to: set both"),
        ({"sleep_to": "6:30"}, "sleep_from/sleep_to: must look like"),
        ({"sleep_to": "23:00"}, "sleep_from/sleep_to: the times must differ"),
        ({"quays": [{"id": "104050", "name": "X"}]}, "quays: quay #1: id"),
    ],
)
def test_invalid_options(tmp_path, change, message):
    with pytest.raises(ValueError, match=message):
        config_from_options(_write(tmp_path, OPTIONS | change), {})


def test_rotation_as_a_number_works_too(tmp_path):
    assert config_from_options(_write(tmp_path, OPTIONS | {"rotation": 90}), {}).rotation == 90
