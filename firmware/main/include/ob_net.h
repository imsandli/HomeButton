#pragma once

#include <stdbool.h>
#include <stddef.h>
#include "esp_err.h"
#include "i2c_mcp23008.h"
#include "serial_provision.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Start Core 0 W5500 Ethernet (if detected) or Wi-Fi STA, mDNS (_homebutton._tcp.local
 *        with NVS ws_url fallback), esp_websocket_client, and esp-mqtt tasks.
 */
esp_err_t ob_net_start(const ob_provision_cfg_t *prov_cfg, const ob_mcp_topology_t *topology);

/**
 * @brief Set the time zone the server sent last, from NVS. Call before the UI and dimming start.
 */
void ob_net_restore_timezone(void);

/**
 * @brief Snapshot current network status for the GPIO9 info modal.
 */
void ob_net_get_status(char *ip_out, size_t ip_sz, int *rssi_out, bool *is_eth_out, bool *ws_connected_out);

/**
 * @brief Publish a QoS 1 button event to homebutton/{mac}/btn/{slot}/event.
 */
esp_err_t ob_net_publish_button_event(
    const char *slot_name,
    const char *event_type,
    const char *active_page_id
);

/**
 * @brief Publish periodic telemetry to homebutton/{mac}/telemetry.
 */
esp_err_t ob_net_publish_telemetry(float temp_c, const char *active_page_id);

/**
 * @brief Send device.health (reset reason, uptime, heap, RSSI, page) to the server over WebSocket.
 */
esp_err_t ob_net_send_health(void);

/**
 * @brief Send one flushed area of a display as part of a screenshot: a text frame
 *        shot.chunk with the geometry, then a binary frame with the RGB565 pixels
 *        (little-endian, as LVGL rendered them).
 */
esp_err_t ob_net_send_shot_chunk(uint8_t display, uint16_t disp_w, uint16_t disp_h,
                                 uint16_t x1, uint16_t y1, uint16_t x2, uint16_t y2,
                                 const uint8_t *pixels, size_t len);

/**
 * @brief Tell the server that all displays of a screenshot have been sent.
 */
esp_err_t ob_net_send_shot_done(uint8_t displays);

/**
 * @brief Tell the server which page is visible (ui.page_active), so it can send that page's values.
 */
esp_err_t ob_net_send_page_active(const char *page_id);

/**
 * @brief Close (true) or reopen (false) the server WebSocket, to free its TLS memory for a
 *        firmware download. Must not be called from the WebSocket's own event handler.
 */
void ob_net_ws_pause(bool pause);

#ifdef __cplusplus
}
#endif
