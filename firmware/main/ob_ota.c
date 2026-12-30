#include "ob_ota.h"

#include <ctype.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "esp_crt_bundle.h"
#include "esp_heap_caps.h"
#include "esp_http_client.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_rom_crc.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "mbedtls/sha256.h"
#include "ob_net.h"
#include "ob_ui.h"

#define OTA_READ_BUF_BYTES 4096

static const char *TAG = "ob_ota";

typedef struct {
    char url[256];
    char sha256[65];
} ota_job_t;

static volatile bool s_ota_running = false;
/* For the supervisor (ob_health): when the download last moved, and how the last update ended.
 * A download that stops moving is ended by a restart, the one cure that always worked. */
static volatile int64_t s_ota_started_ms = 0;
static volatile int64_t s_ota_progress_ms = 0;
static volatile int64_t s_ota_failed_ms = 0;
static char s_ota_last_error[32] = "";

static int64_t now_ms(void)
{
    return esp_timer_get_time() / 1000;
}

bool ob_ota_get_state(int64_t *started_ms, int64_t *progress_ms, int64_t *failed_ms)
{
    if (started_ms != NULL) *started_ms = s_ota_started_ms;
    if (progress_ms != NULL) *progress_ms = s_ota_progress_ms;
    if (failed_ms != NULL) *failed_ms = s_ota_failed_ms;
    return s_ota_running;
}

const char *ob_ota_last_error(void)
{
    return s_ota_last_error;
}

void ob_ota_clear_failed(void)
{
    s_ota_failed_ms = 0;
}

static bool hex_equal_ci(const char *a, const char *b)
{
    if (strlen(a) != 64 || strlen(b) != 64) {
        return false;
    }
    int diff = 0;
    for (size_t i = 0; i < 64; i++) {
        diff |= (tolower((unsigned char)a[i]) != tolower((unsigned char)b[i]));
    }
    return diff == 0;
}

#if CONFIG_OB_KEEP_VENDOR_APP
/* Dual boot: our updates alternate between ota_1 and ota_2. ota_0 holds the vendor firmware and
 * is never a target, also not when one of our slots is missing. */
static const esp_partition_t *next_own_slot(void)
{
    const esp_partition_t *running = esp_ota_get_running_partition();
    const esp_partition_t *a = esp_partition_find_first(ESP_PARTITION_TYPE_APP, ESP_PARTITION_SUBTYPE_APP_OTA_1, NULL);
    const esp_partition_t *b = esp_partition_find_first(ESP_PARTITION_TYPE_APP, ESP_PARTITION_SUBTYPE_APP_OTA_2, NULL);
    if (running == NULL || a == NULL || b == NULL) {
        return NULL;
    }
    return (running == a) ? b : a;
}

typedef struct {
    uint32_t ota_seq;
    uint8_t seq_label[20];
    uint32_t ota_state;
    uint32_t crc;
} ob_otadata_entry_t;

/*
 * Written by hand instead of esp_ota_set_boot_partition(): that would mark the vendor image as
 * "new", and a vendor bootloader with rollback would fall back to us after the vendor
 * firmware's second start, because that firmware may never confirm itself. State "undefined"
 * is the one every bootloader simply boots.
 */
esp_err_t ob_ota_boot_vendor(void)
{
    const esp_partition_t *ota = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_OTA, NULL);
    const esp_partition_t *vendor = esp_partition_find_first(ESP_PARTITION_TYPE_APP, ESP_PARTITION_SUBTYPE_APP_OTA_0, NULL);
    if (ota == NULL || vendor == NULL || ota->size < 2 * 0x1000) {
        return ESP_ERR_NOT_FOUND;
    }
    uint8_t magic = 0;
    if (esp_partition_read(vendor, 0, &magic, 1) != ESP_OK || magic != 0xE9) {
        ESP_LOGE(TAG, "No firmware image in ota_0; staying");
        return ESP_ERR_NOT_FOUND;
    }
    uint32_t slots = 0;
    esp_partition_iterator_t it = esp_partition_find(ESP_PARTITION_TYPE_APP, ESP_PARTITION_SUBTYPE_ANY, NULL);
    for (; it != NULL; it = esp_partition_next(it)) {
        const esp_partition_t *p = esp_partition_get(it);
        if (p->subtype >= ESP_PARTITION_SUBTYPE_APP_OTA_MIN && p->subtype < ESP_PARTITION_SUBTYPE_APP_OTA_MAX) {
            slots++;
        }
    }
    if (slots == 0) {
        return ESP_ERR_NOT_FOUND;
    }

    uint32_t best_seq = 0;
    int best_idx = -1;
    for (int i = 0; i < 2; i++) {
        ob_otadata_entry_t e;
        if (esp_partition_read(ota, (size_t)i * 0x1000, &e, sizeof(e)) != ESP_OK) {
            return ESP_FAIL;
        }
        bool valid = e.ota_seq != UINT32_MAX && e.crc == esp_rom_crc32_le(UINT32_MAX, (const uint8_t *)&e.ota_seq, 4);
        if (valid && (best_idx < 0 || e.ota_seq > best_seq)) {
            best_seq = e.ota_seq;
            best_idx = i;
        }
    }
    /* The bootloader starts slot (seq - 1) % slots of the entry with the highest seq. */
    uint32_t seq = best_seq + 1;
    while ((seq - 1) % slots != 0) {
        seq++;
    }
    ob_otadata_entry_t next;
    memset(&next, 0xFF, sizeof(next));
    next.ota_seq = seq;
    next.crc = esp_rom_crc32_le(UINT32_MAX, (const uint8_t *)&next.ota_seq, 4);
    size_t offset = (best_idx == 0) ? 0x1000 : 0; /* the entry that is not the current one */
    esp_err_t err = esp_partition_erase_range(ota, offset, 0x1000);
    if (err == ESP_OK) {
        err = esp_partition_write(ota, offset, &next, sizeof(next));
    }
    ESP_LOGW(TAG, "Selected the vendor firmware for the next start (seq %u): %s", (unsigned)seq, esp_err_to_name(err));
    return err;
}
#else
esp_err_t ob_ota_boot_vendor(void)
{
    return ESP_ERR_NOT_SUPPORTED;
}
#endif

/* End of a failed update: allow the next one and reopen the server link. The supervisor then
 * watches that the link really comes back. */
static void ota_release(const char *error)
{
    snprintf(s_ota_last_error, sizeof(s_ota_last_error), "%s", error);
    ESP_LOGE(TAG, "Update failed: %s", error);
    s_ota_failed_ms = now_ms();
    s_ota_running = false;
    ob_net_ws_pause(false);
}

static void ota_worker_task(void *arg)
{
    ota_job_t *job = (ota_job_t *)arg;
#if CONFIG_OB_KEEP_VENDOR_APP
    const esp_partition_t *update_part = next_own_slot();
#else
    const esp_partition_t *update_part = esp_ota_get_next_update_partition(NULL);
#endif
    if (update_part == NULL) {
        free(job);
        ota_release("no_slot");
        vTaskDelete(NULL);
        return;
    }

    /* No room for two TLS connections on a board without PSRAM (heap fell to 3.5 KB and the
     * download failed): close the server link for the download. It comes back in ota_release(),
     * or with the restart into the new image. */
    ob_net_ws_pause(true);
    vTaskDelay(pdMS_TO_TICKS(500));
    ESP_LOGI(TAG, "Starting OTA download from %s into %s (free_internal=%u)", job->url, update_part->label,
             (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL));
    ob_ui_post_ota_status(true, 0, "Connecting...");

    esp_http_client_config_t http_cfg = {
        .url = job->url,
        .timeout_ms = 15000,
        .buffer_size = OTA_READ_BUF_BYTES,
    };
    /* https:// needs a way to verify the server; without one esp-tls refuses to start. */
    if (strncmp(job->url, "https://", 8) == 0) {
        http_cfg.crt_bundle_attach = esp_crt_bundle_attach;
    }
    esp_http_client_handle_t client = esp_http_client_init(&http_cfg);
    if (client == NULL) {
        ob_ui_post_ota_status(true, 0, "HTTP init failed");
        vTaskDelay(pdMS_TO_TICKS(3000));
        ob_ui_post_ota_status(false, 0, "");
        free(job);
        ota_release("http_init");
        vTaskDelete(NULL);
        return;
    }

    esp_err_t err = esp_http_client_open(client, 0);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "OTA HTTP open failed: %s", esp_err_to_name(err));
        ob_ui_post_ota_status(true, 0, "Download connect failed");
        vTaskDelay(pdMS_TO_TICKS(3000));
        ob_ui_post_ota_status(false, 0, "");
        esp_http_client_cleanup(client);
        free(job);
        ota_release("connect");
        vTaskDelete(NULL);
        return;
    }
    s_ota_progress_ms = now_ms();
    int64_t content_len = esp_http_client_fetch_headers(client);
    int status = esp_http_client_get_status_code(client);
    if (content_len < 0 || status != 200) {
        ESP_LOGE(TAG, "OTA HTTP answer: status=%d length=%lld", status, (long long)content_len);
        ob_ui_post_ota_status(true, 0, "Download refused");
        vTaskDelay(pdMS_TO_TICKS(3000));
        ob_ui_post_ota_status(false, 0, "");
        esp_http_client_close(client);
        esp_http_client_cleanup(client);
        free(job);
        ota_release("http_status");
        vTaskDelete(NULL);
        return;
    }
    s_ota_progress_ms = now_ms();
    ob_ui_post_ota_status(true, 0, "Downloading... 0%");

    esp_ota_handle_t ota_handle = 0;
    err = esp_ota_begin(update_part, OTA_WITH_SEQUENTIAL_WRITES, &ota_handle);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "esp_ota_begin failed: %s", esp_err_to_name(err));
        ob_ui_post_ota_status(true, 0, "Flash begin failed");
        vTaskDelay(pdMS_TO_TICKS(3000));
        ob_ui_post_ota_status(false, 0, "");
        esp_http_client_close(client);
        esp_http_client_cleanup(client);
        free(job);
        ota_release("flash_begin");
        vTaskDelete(NULL);
        return;
    }

    uint8_t *buf = malloc(OTA_READ_BUF_BYTES);
    if (buf == NULL) {
        ESP_LOGE(TAG, "Failed allocating %u-byte OTA read buffer", (unsigned)OTA_READ_BUF_BYTES);
        esp_ota_abort(ota_handle);
        ob_ui_post_ota_status(true, 0, "Out of memory");
        vTaskDelay(pdMS_TO_TICKS(3000));
        ob_ui_post_ota_status(false, 0, "");
        esp_http_client_close(client);
        esp_http_client_cleanup(client);
        free(job);
        ota_release("no_memory");
        vTaskDelete(NULL);
        return;
    }

    mbedtls_sha256_context sha_ctx;
    mbedtls_sha256_init(&sha_ctx);
    mbedtls_sha256_starts(&sha_ctx, 0);

    bool write_ok = true;
    int64_t total_read = 0;
    uint8_t last_pct = 0;
    while (1) {
        int read_len = esp_http_client_read(client, (char *)buf, OTA_READ_BUF_BYTES);
        if (read_len < 0) {
            ESP_LOGE(TAG, "OTA HTTP read error");
            write_ok = false;
            break;
        }
        if (read_len == 0) {
            break;
        }
        mbedtls_sha256_update(&sha_ctx, buf, (size_t)read_len);
        err = esp_ota_write(ota_handle, buf, (size_t)read_len);
        if (err != ESP_OK) {
            ESP_LOGE(TAG, "esp_ota_write failed: %s", esp_err_to_name(err));
            write_ok = false;
            break;
        }
        total_read += read_len;
        s_ota_progress_ms = now_ms();
        if (content_len > 0) {
            uint8_t pct = (uint8_t)((total_read * 100LL) / content_len);
            if (pct > 100U) pct = 100U;
            if (pct >= (uint8_t)(last_pct + 5U) || pct == 100U) {
                last_pct = pct;
                char msg[40];
                snprintf(msg, sizeof(msg), "Downloading... %u%%", (unsigned)pct);
                ob_ui_post_ota_status(true, pct, msg);
            }
        }
    }

    free(buf);

    uint8_t digest[32];
    mbedtls_sha256_finish(&sha_ctx, digest);
    mbedtls_sha256_free(&sha_ctx);

    esp_http_client_close(client);
    esp_http_client_cleanup(client);

    ob_ui_post_ota_status(true, 100, "Verifying SHA-256...");

    char actual_hex[65];
    for (size_t i = 0; i < 32; i++) {
        snprintf(&actual_hex[i * 2], 3, "%02x", digest[i]);
    }
    actual_hex[64] = '\0';

    if (!write_ok || !hex_equal_ci(actual_hex, job->sha256)) {
        ESP_LOGE(TAG, "OTA verification failed (expected=%s actual=%s)", job->sha256, actual_hex);
        esp_ota_abort(ota_handle);
        ob_ui_post_ota_status(true, 0, write_ok ? "SHA-256 mismatch!" : "Download error!");
        vTaskDelay(pdMS_TO_TICKS(3000));
        ob_ui_post_ota_status(false, 0, "");
        free(job);
        ota_release(!write_ok ? "download" : (content_len > 0 && total_read < content_len) ? "incomplete" : "checksum");
        vTaskDelete(NULL);
        return;
    }

    err = esp_ota_end(ota_handle);
    if (err == ESP_OK) {
        err = esp_ota_set_boot_partition(update_part);
    }
    if (err == ESP_OK) {
        ESP_LOGI(TAG, "OTA SHA-256 verified (%s); rebooting into %s", actual_hex, update_part->label);
        ob_ui_post_ota_status(true, 100, "Complete! Rebooting...");
        free(job);
        vTaskDelay(pdMS_TO_TICKS(800));
        esp_restart();
    } else {
        ESP_LOGE(TAG, "OTA finalize failed: %s", esp_err_to_name(err));
        ob_ui_post_ota_status(true, 0, "OTA finalize failed");
        vTaskDelay(pdMS_TO_TICKS(3000));
        ob_ui_post_ota_status(false, 0, "");
    }

    free(job);
    ota_release("finalize");
    vTaskDelete(NULL);
}

esp_err_t ob_ota_start(const char *url, const char *expected_sha256_hex)
{
    if (url == NULL || expected_sha256_hex == NULL || strlen(expected_sha256_hex) != 64) {
        return ESP_ERR_INVALID_ARG;
    }
    if (s_ota_running) {
        return ESP_ERR_INVALID_STATE;
    }

    ota_job_t *job = calloc(1, sizeof(ota_job_t));
    if (job == NULL) {
        return ESP_ERR_NO_MEM;
    }
    snprintf(job->url, sizeof(job->url), "%s", url);
    snprintf(job->sha256, sizeof(job->sha256), "%s", expected_sha256_hex);

    s_ota_started_ms = s_ota_progress_ms = now_ms();
    s_ota_failed_ms = 0;
    s_ota_last_error[0] = '\0';
    s_ota_running = true;
    BaseType_t ok = xTaskCreatePinnedToCore(ota_worker_task, "ob_ota", 6144, job, 4, NULL, 0);
    if (ok != pdPASS) {
        free(job);
        s_ota_running = false;
        return ESP_ERR_NO_MEM;
    }
    return ESP_OK;
}

void ob_ota_confirm_valid_image(void)
{
    const esp_partition_t *running = esp_ota_get_running_partition();
    esp_ota_img_states_t state = ESP_OTA_IMG_UNDEFINED;
    if (esp_ota_get_state_partition(running, &state) == ESP_OK && state == ESP_OTA_IMG_PENDING_VERIFY) {
        ESP_LOGI(TAG, "Confirming OTA image valid (canceling rollback)");
        ESP_ERROR_CHECK_WITHOUT_ABORT(esp_ota_mark_app_valid_cancel_rollback());
    }
}
