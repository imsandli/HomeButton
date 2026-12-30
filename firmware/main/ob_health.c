/*
 * Supervisor for the panel: the original firmware hangs now and then and only a power cycle
 * helps. Here three things restart the panel on their own:
 *   - the task watchdog (sdkconfig: panic after 20 s; the idle tasks and the UI task are watched),
 *   - this task, when the network or the server link stay down or the heap stays nearly empty,
 *   - any panic (ESP-IDF default: print and reboot).
 * The reason survives in RTC memory and is reported to the server after the restart.
 */
#include "ob_health.h"

#include <stdio.h>
#include <string.h>
#include "esp_attr.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "display_spi.h"
#include "ob_net.h"
#include "ob_ota.h"

static const char *TAG = "ob_health";

#define HEALTH_MAGIC          0x4f424831u /* "OBH1" */
#define CHECK_PERIOD_MS       5000
#define LINK_DOWN_RESTART_S   300         /* no IP address for 5 min */
#define SERVER_DOWN_RESTART_S 1800        /* no server link for 30 min */
#define NET_RESTART_LIMIT     3           /* then stop: the server is probably just off */
#define LOW_HEAP_BYTES        (12 * 1024)
#define LOW_HEAP_RESTART_S    60
#define HEALTH_REPORT_S       60
#define OTA_STALL_RESTART_S   45          /* a download that has not moved for this long */
#define OTA_TOTAL_RESTART_S   600         /* or one that takes longer than this in all */
#define OTA_RELINK_RESTART_S  120         /* no server link this long after a failed update */
#define OWN_LEVELS_AFTER_S    120         /* server gone this long: its brightness no longer counts */

typedef struct {
    uint32_t magic;
    uint32_t net_restarts; /* consecutive restarts for network reasons */
    uint32_t wd_restarts;  /* all restarts triggered here since power-on */
    char reason[24];
} health_rtc_t;

static RTC_NOINIT_ATTR health_rtc_t s_rtc;
static char s_last_wd_reason[24];
static const char *s_reset_reason = "unknown";
static bool s_provisioned = false;

static const char *reset_reason_name(esp_reset_reason_t r)
{
    switch (r) {
    case ESP_RST_POWERON:   return "power_on";
    case ESP_RST_EXT:       return "external";
    case ESP_RST_SW:        return "software";
    case ESP_RST_PANIC:     return "panic";
    case ESP_RST_INT_WDT:   return "interrupt_watchdog";
    case ESP_RST_TASK_WDT:  return "task_watchdog";
    case ESP_RST_WDT:       return "other_watchdog";
    case ESP_RST_DEEPSLEEP: return "deep_sleep";
    case ESP_RST_BROWNOUT:  return "brownout";
    case ESP_RST_USB:       return "usb";
    default:                return "unknown";
    }
}

void ob_health_init(void)
{
    esp_reset_reason_t r = esp_reset_reason();
    s_reset_reason = reset_reason_name(r);
    if (s_rtc.magic != HEALTH_MAGIC || r == ESP_RST_POWERON || r == ESP_RST_BROWNOUT) {
        memset(&s_rtc, 0, sizeof(s_rtc));
        s_rtc.magic = HEALTH_MAGIC;
    }
    s_rtc.reason[sizeof(s_rtc.reason) - 1] = '\0';
    snprintf(s_last_wd_reason, sizeof(s_last_wd_reason), "%s", s_rtc.reason);
    s_rtc.reason[0] = '\0';
    ESP_LOGW(TAG, "Boot: reset_reason=%s watchdog_reason=%s net_restarts=%u",
             s_reset_reason, s_last_wd_reason[0] ? s_last_wd_reason : "-", (unsigned)s_rtc.net_restarts);
}

void ob_health_restart(const char *reason)
{
    snprintf(s_rtc.reason, sizeof(s_rtc.reason), "%s", reason ? reason : "unknown");
    s_rtc.wd_restarts++;
    ESP_LOGE(TAG, "Restarting: %s", s_rtc.reason);
    vTaskDelay(pdMS_TO_TICKS(200));
    esp_restart();
}

void ob_health_fill_json(cJSON *obj)
{
    if (obj == NULL) return;
    cJSON_AddStringToObject(obj, "reset_reason", s_reset_reason);
    cJSON_AddStringToObject(obj, "watchdog_reason", s_last_wd_reason);
    cJSON_AddNumberToObject(obj, "watchdog_restarts", (double)s_rtc.wd_restarts);
    cJSON_AddNumberToObject(obj, "uptime_s", (double)(esp_timer_get_time() / 1000000LL));
    cJSON_AddNumberToObject(obj, "heap_free", (double)heap_caps_get_free_size(MALLOC_CAP_INTERNAL));
    cJSON_AddNumberToObject(obj, "heap_min", (double)heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL));
    cJSON_AddNumberToObject(obj, "heap_largest", (double)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));
    cJSON_AddStringToObject(obj, "ota_error", ob_ota_last_error());
}

static void health_task(void *arg)
{
    (void)arg;
    uint32_t link_down_s = 0, server_down_s = 0, low_heap_s = 0, report_s = HEALTH_REPORT_S;
    const uint32_t step_s = CHECK_PERIOD_MS / 1000;

    while (1) {
        vTaskDelay(pdMS_TO_TICKS(CHECK_PERIOD_MS));

        char ip[20] = "0.0.0.0";
        bool ws_ok = false;
        ob_net_get_status(ip, sizeof(ip), NULL, NULL, &ws_ok);
        bool link_ok = (strcmp(ip, "0.0.0.0") != 0);

        link_down_s = link_ok ? 0 : link_down_s + step_s;
        server_down_s = ws_ok ? 0 : server_down_s + step_s;
        if (ws_ok) {
            s_rtc.net_restarts = 0;
        }

        if (s_provisioned && s_rtc.net_restarts < NET_RESTART_LIMIT) {
            if (link_down_s >= LINK_DOWN_RESTART_S) {
                s_rtc.net_restarts++;
                ob_health_restart("no_network");
            }
            if (server_down_s >= SERVER_DOWN_RESTART_S) {
                s_rtc.net_restarts++;
                ob_health_restart("no_server");
            }
        }

        /* Firmware update. Twice a download stopped at 226 KB on a weak link and the panel stayed
         * off the server until someone cut its power. A restart does the same without a person:
         * the running firmware is untouched until an update has been verified. */
        int64_t ota_started = 0, ota_progress = 0, ota_failed = 0;
        int64_t now_ms = esp_timer_get_time() / 1000;
        if (ob_ota_get_state(&ota_started, &ota_progress, &ota_failed)) {
            if (now_ms - ota_progress >= OTA_STALL_RESTART_S * 1000LL) {
                ob_health_restart("ota_stalled");
            }
            if (now_ms - ota_started >= OTA_TOTAL_RESTART_S * 1000LL) {
                ob_health_restart("ota_too_long");
            }
        } else if (ota_failed != 0) {
            if (ws_ok) {
                ob_ota_clear_failed();
            } else if (now_ms - ota_failed >= OTA_RELINK_RESTART_S * 1000LL) {
                ob_health_restart("ota_no_relink");
            }
        }

        if (server_down_s >= OWN_LEVELS_AFTER_S) {
            display_spi_clear_server_levels();
        }

        size_t free_now = heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
        low_heap_s = (free_now < LOW_HEAP_BYTES) ? low_heap_s + step_s : 0;
        if (low_heap_s >= LOW_HEAP_RESTART_S) {
            ob_health_restart("low_heap");
        }

        report_s += step_s;
        if (ws_ok && report_s >= HEALTH_REPORT_S) {
            report_s = 0;
            ob_net_send_health();
        }
    }
}

void ob_health_start(bool provisioned)
{
    s_provisioned = provisioned;
    xTaskCreatePinnedToCore(health_task, "ob_health", 3072, NULL, 2, NULL, 0);
}
