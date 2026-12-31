#pragma once

#include <string>

#include <esp_http_client.h>

#include "esphome/components/display/display_buffer.h"
#include "esphome/components/spi/spi.h"
#include "esphome/core/component.h"
#include "esphome/core/hal.h"

namespace esphome {
namespace epd_7in5b_partial {

// Waveshare 7.5" e-Paper (B) V2/V3, 800x480, UC8179-class controller.
//
// Drives the panel as black/white only (red is never used):
//  * full refresh: the panel's normal BWR mode with an empty red plane
//  * partial refresh: the panel's BW OTP mode, sending only the rectangle that
//    changed since the last refresh (the sequence from Waveshare's
//    EPD_7in5b_V2 reference driver: Init_Part + Display_Partial)
//
// Pixel buffer: 1 bit per pixel, bit set = "on" = black ink. The panel's
// convention is the opposite (1 = white), so data is inverted when sent.
class EPD7in5BPartial : public display::DisplayBuffer,
                        public spi::SPIDevice<spi::BIT_ORDER_MSB_FIRST, spi::CLOCK_POLARITY_LOW,
                                              spi::CLOCK_PHASE_LEADING, spi::DATA_RATE_4MHZ> {
 public:
  static constexpr int WIDTH = 800;
  static constexpr int HEIGHT = 480;
  static constexpr uint32_t ROW_BYTES = WIDTH / 8;
  static constexpr uint32_t BUFFER_SIZE = ROW_BYTES * HEIGHT;

  void set_dc_pin(GPIOPin *pin) { this->dc_pin_ = pin; }
  void set_reset_pin(GPIOPin *pin) { this->reset_pin_ = pin; }
  void set_busy_pin(GPIOPin *pin) { this->busy_pin_ = pin; }
  void set_full_update_every(uint32_t n) { this->full_update_every_ = n; }
  void set_partial_updates(bool enabled) { this->partial_updates_ = enabled; }
  void set_busy_timeout(uint32_t ms) { this->busy_timeout_ms_ = ms; }
  void set_frame_url(const std::string &url) { this->frame_url_ = url; }
  void set_http_timeout(uint32_t ms) { this->http_timeout_ms_ = ms; }

  // Make the next update a full refresh (e.g. from a button, to clear ghosting).
  void request_full_update() { this->force_full_ = true; }

  void setup() override;
  void update() override;
  void loop() override;
  void dump_config() override;
  float get_setup_priority() const override { return setup_priority::PROCESSOR; }

  void fill(Color color) override;
  display::DisplayType get_display_type() override { return display::DisplayType::DISPLAY_TYPE_BINARY; }

 protected:
  int get_width_internal() override { return WIDTH; }
  int get_height_internal() override { return HEIGHT; }
  void draw_absolute_pixel_internal(int x, int y, Color color) override;

  // Low-level panel access.
  void reset_panel_();
  bool wait_until_idle_();
  void command_(uint8_t cmd);
  void data_(uint8_t value);
  void data_array_(const uint8_t *data, size_t len);
  void command_data_(uint8_t cmd, std::initializer_list<uint8_t> values);
  // Send rows [y0, y1] and byte columns [xb0, xb1] of `src`, inverted.
  void send_window_(const uint8_t *src, uint32_t xb0, uint32_t xb1, uint32_t y0, uint32_t y1);

  // Panel sequences.
  void init_full_();
  void init_partial_();
  void sleep_();

  // A refresh is started by update() and finished by loop() once BUSY goes
  // high, so the panel's 1.5-30 s refresh never blocks the main loop.
  void start_full_refresh_();
  bool find_changed_area_(uint32_t &xb0, uint32_t &xb1, uint32_t &y0, uint32_t &y1);
  void start_partial_refresh_(uint32_t xb0, uint32_t xb1, uint32_t y0, uint32_t y1);
  void start_display_refresh_();
  void finish_refresh_(bool ok);

  // Frame download (frame_url mode).
  enum class FetchResult { NEW_FRAME, NOT_MODIFIED, FAILED };
  FetchResult fetch_frame_();
  static esp_err_t http_event_handler_(esp_http_client_event_t *evt);

  enum class Phase { IDLE, FULL, PARTIAL };
  Phase phase_{Phase::IDLE};
  uint32_t phase_start_{0};
  uint32_t win_xb0_{0}, win_xb1_{0}, win_y0_{0}, win_y1_{0};  // rectangle of the running partial refresh
  bool pending_update_{false};  // an update was requested during a refresh

  GPIOPin *dc_pin_{nullptr};
  GPIOPin *reset_pin_{nullptr};
  GPIOPin *busy_pin_{nullptr};

  // What the panel currently shows; needed as "old data" for partial refresh.
  uint8_t *shown_{nullptr};
  bool shown_valid_{false};

  bool force_full_{true};
  bool partial_updates_{true};
  uint32_t full_update_every_{30};
  uint32_t partials_since_full_{0};
  uint32_t busy_timeout_ms_{45000};

  std::string frame_url_;
  uint32_t http_timeout_ms_{10000};
  std::string etag_;          // ETag of the frame in buffer_, sent as If-None-Match
  std::string pending_etag_;  // ETag of the response being downloaded
  bool has_frame_{false};     // buffer_ holds a downloaded frame
};

}  // namespace epd_7in5b_partial
}  // namespace esphome
