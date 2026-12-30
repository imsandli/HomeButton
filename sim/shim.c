/* Stand-ins for the ESP-IDF, FreeRTOS and hardware functions the UI code uses, built on pthreads.
 * Displays draw nowhere; the screenshot path (ob_net_send_shot_chunk) writes what was rendered. */
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "display_spi.h"
#include "esp_littlefs.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "ob_net.h"
#include "ws2812.h"

int sim_verbose = 0;
FILE *sim_shot_file = NULL;
volatile int sim_shot_done = 0;

/* --- time --- */
int64_t esp_timer_get_time(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000LL + ts.tv_nsec / 1000;
}

struct sim_timer { void (*cb)(void *); void *arg; uint64_t period_us; };

static void *timer_thread(void *p)
{
    struct sim_timer *t = p;
    for (;;) { usleep((useconds_t)t->period_us); t->cb(t->arg); }
    return NULL;
}

esp_err_t esp_timer_create(const esp_timer_create_args_t *args, esp_timer_handle_t *out)
{
    struct sim_timer *t = calloc(1, sizeof(*t));
    t->cb = args->callback; t->arg = args->arg; *out = t;
    return ESP_OK;
}

esp_err_t esp_timer_start_periodic(esp_timer_handle_t t, uint64_t period_us)
{
    pthread_t th;
    t->period_us = period_us;
    pthread_create(&th, NULL, timer_thread, t);
    return ESP_OK;
}

/* --- tasks, queues, mutexes --- */
void vTaskDelay(TickType_t ticks) { usleep((useconds_t)ticks * 1000); }

struct task_start { TaskFunction_t fn; void *arg; };
static void *task_thread(void *p) { struct task_start s = *(struct task_start *)p; free(p); s.fn(s.arg); return NULL; }

BaseType_t xTaskCreatePinnedToCore(TaskFunction_t fn, const char *name, uint32_t stack, void *arg,
                                   UBaseType_t prio, TaskHandle_t *out, BaseType_t core)
{
    (void)name; (void)stack; (void)prio; (void)core;
    struct task_start *s = malloc(sizeof(*s));
    pthread_t th;
    s->fn = fn; s->arg = arg;
    pthread_create(&th, NULL, task_thread, s);
    if (out) *out = NULL;
    return pdPASS;
}

struct sim_queue { pthread_mutex_t m; size_t len, item, head, count; unsigned char *buf; };

QueueHandle_t xQueueCreate(UBaseType_t len, UBaseType_t item_size)
{
    struct sim_queue *q = calloc(1, sizeof(*q));
    pthread_mutex_init(&q->m, NULL);
    q->len = len; q->item = item_size; q->buf = malloc((size_t)len * item_size);
    return q;
}

BaseType_t xQueueSend(QueueHandle_t q, const void *item, TickType_t wait)
{
    (void)wait;
    BaseType_t ok = pdFALSE;
    pthread_mutex_lock(&q->m);
    if (q->count < q->len) {
        memcpy(q->buf + ((q->head + q->count) % q->len) * q->item, item, q->item);
        q->count++; ok = pdTRUE;
    }
    pthread_mutex_unlock(&q->m);
    return ok;
}

BaseType_t xQueueReceive(QueueHandle_t q, void *item, TickType_t wait)
{
    (void)wait;
    BaseType_t ok = pdFALSE;
    pthread_mutex_lock(&q->m);
    if (q->count > 0) {
        memcpy(item, q->buf + q->head * q->item, q->item);
        q->head = (q->head + 1) % q->len; q->count--; ok = pdTRUE;
    }
    pthread_mutex_unlock(&q->m);
    return ok;
}

struct sim_mutex { pthread_mutex_t m; };

SemaphoreHandle_t xSemaphoreCreateMutex(void)
{
    struct sim_mutex *m = calloc(1, sizeof(*m));
    pthread_mutexattr_t a;
    pthread_mutexattr_init(&a);
    pthread_mutexattr_settype(&a, PTHREAD_MUTEX_RECURSIVE);
    pthread_mutex_init(&m->m, &a);
    return m;
}
SemaphoreHandle_t xSemaphoreCreateRecursiveMutex(void) { return xSemaphoreCreateMutex(); }
BaseType_t xSemaphoreTake(SemaphoreHandle_t m, TickType_t wait) { (void)wait; pthread_mutex_lock(&m->m); return pdTRUE; }
BaseType_t xSemaphoreGive(SemaphoreHandle_t m) { pthread_mutex_unlock(&m->m); return pdTRUE; }

/* --- storage --- */
esp_err_t esp_vfs_littlefs_register(const esp_vfs_littlefs_conf_t *conf) { mkdir(conf->base_path, 0755); return ESP_OK; }
esp_err_t esp_littlefs_info(const char *label, size_t *total, size_t *used) { (void)label; *total = 10354688; *used = 0; return ESP_OK; }

/* --- hardware --- */
static uint8_t s_buf1[15360]; /* CONFIG_OB_LVGL_BUF_BYTES of the V1 build */
void display_spi_get_dma_buffers(uint8_t **b1, uint8_t **b2, size_t *each) { *b1 = s_buf1; *b2 = NULL; *each = sizeof(s_buf1); }
esp_err_t display_spi_flush(uint8_t slot, ob_btn_side_t side, uint16_t x1, uint16_t y1, uint16_t x2, uint16_t y2, const uint16_t *px)
{ (void)slot; (void)side; (void)x1; (void)y1; (void)x2; (void)y2; (void)px; return ESP_OK; }
esp_err_t display_spi_flush_async(uint8_t slot, ob_btn_side_t side, uint16_t x1, uint16_t y1, uint16_t x2, uint16_t y2, const uint16_t *px)
{ return display_spi_flush(slot, side, x1, y1, x2, y2, px); }
esp_err_t display_spi_flush_wait(void) { return ESP_OK; }
bool display_spi_notify_activity(void) { return false; }
void display_spi_set_brightness_cfg(const ob_brightness_cfg_t *cfg) { (void)cfg; }
ob_mcp_topology_t i2c_mcp23008_get_topology(void) { ob_mcp_topology_t t = {0}; return t; }
static ob_rgb_t s_leds[OB_WS2812_LED_COUNT];
esp_err_t ws2812_get_led(uint8_t i, ob_rgb_t *out) { if (i < OB_WS2812_LED_COUNT) *out = s_leds[i]; return ESP_OK; }
esp_err_t ws2812_set_led(uint8_t idx, ob_rgb_t rgb) { if (idx < OB_WS2812_LED_COUNT) s_leds[idx] = rgb; return ESP_OK; }
esp_err_t ws2812_set_all(const ob_rgb_t colors[OB_WS2812_LED_COUNT], const ob_led_fx_t fx[OB_WS2812_LED_COUNT]) { (void)fx; memcpy(s_leds, colors, sizeof(s_leds)); return ESP_OK; }
esp_err_t ws2812_set_led_fx(uint8_t idx, ob_rgb_t rgb, ob_led_fx_t fx) { (void)fx; return ws2812_set_led(idx, rgb); }

/* --- screenshot sink: one JSON line, then the raw pixels, exactly what the panel sends --- */
esp_err_t ob_net_send_shot_chunk(uint8_t display, uint16_t w, uint16_t h, uint16_t x1, uint16_t y1,
                                 uint16_t x2, uint16_t y2, const uint8_t *px, size_t len)
{
    if (sim_shot_file == NULL) return ESP_FAIL;
    fprintf(sim_shot_file, "{\"display\":%u,\"w\":%u,\"h\":%u,\"x1\":%u,\"y1\":%u,\"x2\":%u,\"y2\":%u,\"len\":%zu}\n",
            display, w, h, x1, y1, x2, y2, len);
    fwrite(px, 1, len, sim_shot_file);
    return ESP_OK;
}
esp_err_t ob_net_send_shot_done(uint8_t displays) { (void)displays; sim_shot_done = 1; return ESP_OK; }
esp_err_t ob_net_send_page_active(const char *page_id) { if (sim_verbose) fprintf(stderr, "page active: %s\n", page_id); return ESP_OK; }
