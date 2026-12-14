#include "epd_7in5b_partial.h"

#include <cinttypes>
#include <cstring>
#include <strings.h>

#include "esphome/components/network/util.h"
#include "esphome/components/watchdog/watchdog.h"
#include "esphome/core/application.h"
#include "esphome/core/helpers.h"
#include "esphome/core/log.h"

namespace esphome {
namespace epd_7in5b_partial {

static const char *const TAG = "epd_7in5b_partial";

// ---------------------------------------------------------------------------
// Component lifecycle

void EPD7in5BPartial::setup() {
  this->init_internal_(BUFFER_SIZE);
  if (this->buffer_ == nullptr) {
    this->mark_failed();
    return;
  }

  RAMAllocator<uint8_t> allocator;
  this->shown_ = allocator.allocate(BUFFER_SIZE);
  if (this->shown_ == nullptr) {
    ESP_LOGW(TAG, "Could not allocate the second frame buffer; partial refresh disabled");
  }

  this->dc_pin_->setup();
  this->dc_pin_->digital_write(false);
  this->reset_pin_->setup();
  this->reset_pin_->digital_write(true);
  this->busy_pin_->setup();

  this->spi_setup();
}

void EPD7in5BPartial::dump_config() {
  LOG_DISPLAY("", "Waveshare 7.5in (B) with partial refresh", this);
  LOG_PIN("  DC Pin: ", this->dc_pin_);
  LOG_PIN("  Reset Pin: ", this->reset_pin_);
  LOG_PIN("  Busy Pin: ", this->busy_pin_);
  ESP_LOGCONFIG(TAG, "  Partial updates: %s", YESNO(this->partial_updates_ && this->shown_ != nullptr));
  ESP_LOGCONFIG(TAG, "  Full update every: %" PRIu32, this->full_update_every_);
  if (!this->frame_url_.empty())
    ESP_LOGCONFIG(TAG, "  Frame URL: %s", this->frame_url_.c_str());
  LOG_UPDATE_INTERVAL(this);
}

void EPD7in5BPartial::update() {
  if (this->phase_ != Phase::IDLE) {
    ESP_LOGD(TAG, "Refresh in progress; updating when it is done");
    this->pending_update_ = true;
    return;
  }

  if (this->frame_url_.empty()) {
    this->do_update_();
  } else {
    if (!network::is_connected()) {
      ESP_LOGD(TAG, "Network not connected yet, skipping update");
      return;
    }
    switch (this->fetch_frame_()) {
      case FetchResult::NEW_FRAME:
        break;
      case FetchResult::NOT_MODIFIED:
        if (this->force_full_ && this->has_frame_)
          break;  // e.g. the "Full refresh" button: redraw the same frame
        ESP_LOGD(TAG, "Frame not modified");
        return;
      case FetchResult::FAILED:
        return;
    }
  }

  const bool can_partial = this->partial_updates_ && this->shown_ != nullptr && this->shown_valid_;
  const bool due_full = this->partials_since_full_ + 1 >= this->full_update_every_;

  if (this->force_full_ || !can_partial || due_full) {
    this->start_full_refresh_();
    return;
  }

  uint32_t xb0, xb1, y0, y1;
  if (!this->find_changed_area_(xb0, xb1, y0, y1)) {
    ESP_LOGD(TAG, "Frame unchanged, skipping refresh");
    return;
  }
  this->start_partial_refresh_(xb0, xb1, y0, y1);
}

void EPD7in5BPartial::loop() {
  if (this->phase_ == Phase::IDLE)
    return;
  const bool idle = this->busy_pin_->digital_read();  // BUSY is LOW while refreshing
  if (idle) {
    this->finish_refresh_(true);
  } else if (millis() - this->phase_start_ > this->busy_timeout_ms_) {
    ESP_LOGE(TAG, "Timed out waiting for the refresh (BUSY stayed low)");
    this->finish_refresh_(false);
  }
}

// ---------------------------------------------------------------------------
// Drawing

void EPD7in5BPartial::fill(Color color) {
  std::memset(this->buffer_, color.is_on() ? 0xFF : 0x00, BUFFER_SIZE);
}

void HOT EPD7in5BPartial::draw_absolute_pixel_internal(int x, int y, Color color) {
  if (x < 0 || y < 0 || x >= WIDTH || y >= HEIGHT)
    return;
  const uint32_t pos = (x + y * WIDTH) / 8u;
  const uint8_t mask = 0x80 >> (x & 7);
  if (color.is_on()) {
    this->buffer_[pos] |= mask;
  } else {
    this->buffer_[pos] &= ~mask;
  }
}

// ---------------------------------------------------------------------------
// Low-level panel access

void EPD7in5BPartial::reset_panel_() {
  // Timing from Waveshare's reference driver.
  this->reset_pin_->digital_write(true);
  delay(200);  // NOLINT
  this->reset_pin_->digital_write(false);
  delay(5);  // NOLINT
  this->reset_pin_->digital_write(true);
  delay(200);  // NOLINT
}

// BUSY is LOW while the panel works and HIGH when idle.
bool EPD7in5BPartial::wait_until_idle_() {
  const uint32_t start = millis();
  while (!this->busy_pin_->digital_read()) {
    if (millis() - start > this->busy_timeout_ms_) {
      ESP_LOGE(TAG, "Timed out waiting for the panel (BUSY stayed low)");
      return false;
    }
    App.feed_wdt();
    delay(1);
  }
  delay(20);  // NOLINT
  return true;
}

void EPD7in5BPartial::command_(uint8_t cmd) {
  this->dc_pin_->digital_write(false);
  this->enable();
  this->write_byte(cmd);
  this->disable();
}

void EPD7in5BPartial::data_(uint8_t value) {
  this->dc_pin_->digital_write(true);
  this->enable();
  this->write_byte(value);
  this->disable();
}

void EPD7in5BPartial::data_array_(const uint8_t *data, size_t len) {
  this->dc_pin_->digital_write(true);
  this->enable();
  this->write_array(data, len);
  this->disable();
}

void EPD7in5BPartial::command_data_(uint8_t cmd, std::initializer_list<uint8_t> values) {
  this->command_(cmd);
  for (uint8_t v : values)
    this->data_(v);
}

void EPD7in5BPartial::send_window_(const uint8_t *src, uint32_t xb0, uint32_t xb1, uint32_t y0, uint32_t y1) {
  uint8_t row[ROW_BYTES];
  const uint32_t len = xb1 - xb0 + 1;
  for (uint32_t y = y0; y <= y1; y++) {
    const uint8_t *line = src + y * ROW_BYTES + xb0;
    for (uint32_t i = 0; i < len; i++)
      row[i] = ~line[i];
    this->data_array_(row, len);
    App.feed_wdt();
  }
}

// ---------------------------------------------------------------------------
// Panel sequences (from Waveshare's EPD_7in5b_V2.c)

void EPD7in5BPartial::init_full_() {
  this->reset_panel_();
  this->command_data_(0x01, {0x07, 0x07, 0x3F, 0x3F});  // power setting: VGH/VGL 20V, VDH/VDL 15V
  this->command_data_(0x06, {0x17, 0x17, 0x28, 0x17});  // booster soft start
  this->command_(0x04);                                 // power on
  delay(100);                                           // NOLINT
  this->wait_until_idle_();
  this->command_data_(0x00, {0x0F});                    // panel setting: BWR, LUT from OTP
  this->command_data_(0x61, {0x03, 0x20, 0x01, 0xE0});  // resolution 800x480
  this->command_data_(0x15, {0x00});                    // dual SPI off
  this->command_data_(0x50, {0x11, 0x07});              // VCOM and data interval
  this->command_data_(0x60, {0x22});                    // TCON
}

void EPD7in5BPartial::init_partial_() {
  this->reset_panel_();
  this->command_data_(0x00, {0x1F});  // panel setting: BW only, LUT from OTP
  this->command_(0x04);               // power on
  delay(100);                         // NOLINT
  this->wait_until_idle_();
  this->command_data_(0xE0, {0x02});        // cascade setting: temperature from 0xE5
  this->command_data_(0xE5, {0x6E});        // forced temperature: selects the partial waveform
  this->command_data_(0x50, {0xA9, 0x07});  // VCOM and data interval for partial
}

void EPD7in5BPartial::start_display_refresh_() {
  this->command_(0x12);  // display refresh
  delay(10);             // NOLINT: at least 200 us before BUSY is valid
  this->phase_start_ = millis();
}

void EPD7in5BPartial::sleep_() {
  this->command_data_(0x50, {0xF7});  // border floating
  this->command_(0x02);               // power off
  this->wait_until_idle_();
  this->command_data_(0x07, {0xA5});  // deep sleep (panel RAM is lost)
}

// ---------------------------------------------------------------------------
// Refresh strategies

void EPD7in5BPartial::start_full_refresh_() {
  ESP_LOGI(TAG, "Full refresh");
  this->init_full_();

  this->command_(0x10);  // black/white plane
  this->send_window_(this->buffer_, 0, ROW_BYTES - 1, 0, HEIGHT - 1);

  this->command_(0x13);  // red plane: all zero = no red
  uint8_t zeros[ROW_BYTES] = {0};
  for (int y = 0; y < HEIGHT; y++) {
    this->data_array_(zeros, ROW_BYTES);
    App.feed_wdt();
  }

  this->start_display_refresh_();
  this->phase_ = Phase::FULL;
}

bool EPD7in5BPartial::find_changed_area_(uint32_t &xb0, uint32_t &xb1, uint32_t &y0, uint32_t &y1) {
  bool any = false;
  xb0 = ROW_BYTES;
  xb1 = 0;
  y0 = HEIGHT;
  y1 = 0;
  for (uint32_t y = 0; y < HEIGHT; y++) {
    const uint8_t *a = this->buffer_ + y * ROW_BYTES;
    const uint8_t *b = this->shown_ + y * ROW_BYTES;
    if (std::memcmp(a, b, ROW_BYTES) == 0)
      continue;
    any = true;
    if (y < y0)
      y0 = y;
    y1 = y;
    for (uint32_t i = 0; i < ROW_BYTES; i++) {
      if (a[i] != b[i]) {
        if (i < xb0)
          xb0 = i;
        if (i > xb1)
          xb1 = i;
      }
    }
  }
  return any;
}

void EPD7in5BPartial::start_partial_refresh_(uint32_t xb0, uint32_t xb1, uint32_t y0, uint32_t y1) {
  const uint32_t x0 = xb0 * 8;
  const uint32_t x1 = xb1 * 8 + 7;  // the controller needs the end x to end in 0b111
  ESP_LOGI(TAG, "Partial refresh x=%" PRIu32 "..%" PRIu32 " y=%" PRIu32 "..%" PRIu32, x0, x1, y0, y1);

  this->init_partial_();
  this->command_(0x91);  // enter partial mode
  this->command_data_(0x90, {
                                static_cast<uint8_t>(x0 >> 8), static_cast<uint8_t>(x0 & 0xFF),
                                static_cast<uint8_t>(x1 >> 8), static_cast<uint8_t>(x1 & 0xFF),
                                static_cast<uint8_t>(y0 >> 8), static_cast<uint8_t>(y0 & 0xFF),
                                static_cast<uint8_t>(y1 >> 8), static_cast<uint8_t>(y1 & 0xFF),
                                0x01,  // scan inside the window only
                            });

  // The panel lost its RAM in deep sleep, so give it both frames: what it
  // shows now ("old") and what it should show ("new").
  this->command_(0x10);
  this->send_window_(this->shown_, xb0, xb1, y0, y1);
  this->command_(0x13);
  this->send_window_(this->buffer_, xb0, xb1, y0, y1);

  this->win_xb0_ = xb0;
  this->win_xb1_ = xb1;
  this->win_y0_ = y0;
  this->win_y1_ = y1;
  this->start_display_refresh_();
  this->phase_ = Phase::PARTIAL;
}

void EPD7in5BPartial::finish_refresh_(bool ok) {
  const Phase phase = this->phase_;
  const uint32_t elapsed = millis() - this->phase_start_;
  if (phase == Phase::PARTIAL)
    this->command_(0x92);  // leave partial mode
  this->sleep_();
  this->phase_ = Phase::IDLE;

  if (!ok) {
    // Unknown panel state: start over with a full refresh.
    this->shown_valid_ = false;
    this->force_full_ = true;
  } else if (phase == Phase::FULL) {
    if (this->shown_ != nullptr)
      std::memcpy(this->shown_, this->buffer_, BUFFER_SIZE);
    this->shown_valid_ = true;
    this->force_full_ = false;
    this->partials_since_full_ = 0;
    ESP_LOGI(TAG, "Full refresh done in %" PRIu32 " ms", elapsed);
  } else {
    for (uint32_t y = this->win_y0_; y <= this->win_y1_; y++) {
      const uint32_t offset = y * ROW_BYTES + this->win_xb0_;
      std::memcpy(this->shown_ + offset, this->buffer_ + offset, this->win_xb1_ - this->win_xb0_ + 1);
    }
    this->partials_since_full_++;
    ESP_LOGI(TAG, "Partial refresh done in %" PRIu32 " ms (%" PRIu32 "/%" PRIu32 " before next full)", elapsed,
             this->partials_since_full_, this->full_update_every_ - 1);
  }

  if (this->pending_update_) {
    this->pending_update_ = false;
    this->update();
  }
}

// ---------------------------------------------------------------------------
// Frame download

esp_err_t EPD7in5BPartial::http_event_handler_(esp_http_client_event_t *evt) {
  auto *self = static_cast<EPD7in5BPartial *>(evt->user_data);
  if (evt->event_id == HTTP_EVENT_ON_HEADER && strcasecmp(evt->header_key, "ETag") == 0)
    self->pending_etag_ = evt->header_value;
  return ESP_OK;
}

// Streams the frame straight into buffer_, so it needs no extra RAM. On
// failure buffer_ is restored from what the panel shows.
EPD7in5BPartial::FetchResult EPD7in5BPartial::fetch_frame_() {
  esp_http_client_config_t config{};
  config.url = this->frame_url_.c_str();
  config.timeout_ms = static_cast<int>(this->http_timeout_ms_);
  config.event_handler = &EPD7in5BPartial::http_event_handler_;
  config.user_data = this;
  config.buffer_size = 1024;

  esp_http_client_handle_t client = esp_http_client_init(&config);
  if (client == nullptr) {
    ESP_LOGW(TAG, "Could not create HTTP client");
    return FetchResult::FAILED;
  }
  if (!this->etag_.empty())
    esp_http_client_set_header(client, "If-None-Match", this->etag_.c_str());
  this->pending_etag_.clear();

  // Each blocking HTTP call (DNS + connect, headers, each read) can take up to
  // http_timeout without a chance to feed the task watchdog (5 s by default), so
  // widen it for the duration of the download, as ESPHome's http_request does.
  watchdog::WatchdogManager wdm(3 * this->http_timeout_ms_ + 1000);

  const uint32_t start = millis();
  FetchResult result = FetchResult::FAILED;
  bool touched_buffer = false;
  do {
    esp_err_t err = esp_http_client_open(client, 0);
    App.feed_wdt();
    if (err != ESP_OK) {
      ESP_LOGW(TAG, "Could not connect to %s: %s", this->frame_url_.c_str(), esp_err_to_name(err));
      break;
    }
    const int64_t length = esp_http_client_fetch_headers(client);
    App.feed_wdt();
    const int status = esp_http_client_get_status_code(client);
    if (status == 304) {
      result = FetchResult::NOT_MODIFIED;
      break;
    }
    if (status != 200) {
      ESP_LOGW(TAG, "Frame request failed: HTTP %d", status);
      break;
    }
    if (length != BUFFER_SIZE) {
      ESP_LOGW(TAG, "Frame has %" PRId64 " bytes, expected %" PRIu32 " (Content-Length required)", length,
               BUFFER_SIZE);
      break;
    }

    touched_buffer = true;
    uint32_t total = 0;
    while (total < BUFFER_SIZE) {
      const int n = esp_http_client_read(client, reinterpret_cast<char *>(this->buffer_) + total, BUFFER_SIZE - total);
      App.feed_wdt();
      if (n <= 0)
        break;
      total += n;
    }
    if (total != BUFFER_SIZE) {
      ESP_LOGW(TAG, "Frame download incomplete: %" PRIu32 " of %" PRIu32 " bytes", total, BUFFER_SIZE);
      break;
    }

    result = FetchResult::NEW_FRAME;
    this->etag_ = this->pending_etag_;
    this->has_frame_ = true;
    ESP_LOGD(TAG, "Downloaded frame in %" PRIu32 " ms (ETag %s)", millis() - start,
             this->etag_.empty() ? "none" : this->etag_.c_str());
  } while (false);

  esp_http_client_close(client);
  esp_http_client_cleanup(client);

  if (result == FetchResult::FAILED) {
    // Download the whole frame next time, whatever the server's ETag says.
    this->etag_.clear();
    if (touched_buffer) {
      if (this->shown_ != nullptr && this->shown_valid_) {
        std::memcpy(this->buffer_, this->shown_, BUFFER_SIZE);
      } else {
        this->has_frame_ = false;
      }
    }
  }
  return result;
}

}  // namespace epd_7in5b_partial
}  // namespace esphome
