#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Start asynchronous HTTP OTA download into ota_1 with SHA-256 verification.
 */
esp_err_t ob_ota_start(const char *url, const char *expected_sha256_hex);

/**
 * @brief For the supervisor: true while an update runs; when it started, when the download last
 *        moved and when the last update failed (ms since boot, 0 = never / cleared).
 */
bool ob_ota_get_state(int64_t *started_ms, int64_t *progress_ms, int64_t *failed_ms);

/** @brief Why the last update failed ("" = none failed since the start). */
const char *ob_ota_last_error(void);

/** @brief The server link is back after a failed update: nothing left to watch. */
void ob_ota_clear_failed(void);

/**
 * @brief Mark the currently running OTA partition valid (canceling rollback)
 *        after Wi-Fi + server.welcome succeed.
 */
void ob_ota_confirm_valid_image(void);

/**
 * @brief Dual boot: select the vendor firmware in ota_0 for the next start. The caller restarts.
 *        ESP_ERR_NOT_SUPPORTED on a layout without a vendor firmware.
 */
esp_err_t ob_ota_boot_vendor(void);

#ifdef __cplusplus
}
#endif
