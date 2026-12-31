from esphome import pins
import esphome.codegen as cg
from esphome.components import display, esp32, spi
import esphome.config_validation as cv
from esphome.const import (
    CONF_BUSY_PIN,
    CONF_DC_PIN,
    CONF_FULL_UPDATE_EVERY,
    CONF_ID,
    CONF_LAMBDA,
    CONF_PAGES,
    CONF_RESET_PIN,
)

DEPENDENCIES = ["spi"]
AUTO_LOAD = ["network", "watchdog"]

CONF_PARTIAL_UPDATES = "partial_updates"
CONF_BUSY_TIMEOUT = "busy_timeout"
CONF_FRAME_URL = "frame_url"
CONF_HTTP_TIMEOUT = "http_timeout"

epd_ns = cg.esphome_ns.namespace("epd_7in5b_partial")
EPD7in5BPartial = epd_ns.class_(
    "EPD7in5BPartial", cg.PollingComponent, spi.SPIDevice, display.DisplayBuffer
)

CONFIG_SCHEMA = cv.All(
    display.FULL_DISPLAY_SCHEMA.extend(
        {
            cv.GenerateID(): cv.declare_id(EPD7in5BPartial),
            cv.Required(CONF_DC_PIN): pins.gpio_output_pin_schema,
            cv.Required(CONF_RESET_PIN): pins.gpio_output_pin_schema,
            cv.Required(CONF_BUSY_PIN): pins.gpio_input_pin_schema,
            # One full refresh, then (full_update_every - 1) partial refreshes.
            cv.Optional(CONF_FULL_UPDATE_EVERY, default=30): cv.int_range(min=1),
            # false = always full refresh, for comparison with the stock driver.
            cv.Optional(CONF_PARTIAL_UPDATES, default=True): cv.boolean,
            cv.Optional(
                CONF_BUSY_TIMEOUT, default="45s"
            ): cv.positive_time_period_milliseconds,
            # Download each frame from a server instead of drawing it with a lambda:
            # 48000 bytes, 800x480 at 1 bit per pixel, rows top to bottom,
            # most significant bit = leftmost pixel, bit set = black.
            cv.Optional(CONF_FRAME_URL): cv.url,
            cv.Optional(
                CONF_HTTP_TIMEOUT, default="10s"
            ): cv.positive_time_period_milliseconds,
        }
    )
    .extend(cv.polling_component_schema("60s"))
    .extend(spi.spi_device_schema()),
    cv.has_at_most_one_key(CONF_PAGES, CONF_LAMBDA, CONF_FRAME_URL),
    cv.only_on_esp32,
)

FINAL_VALIDATE_SCHEMA = spi.final_validate_device_schema(
    "epd_7in5b_partial", require_miso=False, require_mosi=True
)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await display.register_display(var, config)
    await spi.register_spi_device(var, config, write_only=True)

    cg.add(var.set_dc_pin(await cg.gpio_pin_expression(config[CONF_DC_PIN])))
    cg.add(var.set_reset_pin(await cg.gpio_pin_expression(config[CONF_RESET_PIN])))
    cg.add(var.set_busy_pin(await cg.gpio_pin_expression(config[CONF_BUSY_PIN])))
    cg.add(var.set_full_update_every(config[CONF_FULL_UPDATE_EVERY]))
    cg.add(var.set_partial_updates(config[CONF_PARTIAL_UPDATES]))
    cg.add(var.set_busy_timeout(config[CONF_BUSY_TIMEOUT]))

    if CONF_FRAME_URL in config:
        esp32.request_http_client()
        cg.add(var.set_frame_url(config[CONF_FRAME_URL]))
        cg.add(var.set_http_timeout(config[CONF_HTTP_TIMEOUT]))

    if CONF_LAMBDA in config:
        lambda_ = await cg.process_lambda(
            config[CONF_LAMBDA], [(display.DisplayRef, "it")], return_type=cg.void
        )
        cg.add(var.set_writer(lambda_))
