#include "ob_config.h"

#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"

static const char *TAG = "ob_config";

static SemaphoreHandle_t s_cfg_mutex = NULL;
static cJSON *s_root = NULL;
static const cJSON *s_payload = NULL;
static int s_config_rev = 0;

const cJSON *ob_config_get_global_locked(void);

/*
 * Split layout ("split": true in ui.config): the pages array holds only id and name of each
 * page. The content of every page lives in flash, and only the visible page is parsed into
 * memory, so memory use does not grow with the number of pages.
 */
#define OB_PAGES_DIR "/fs/pages"
static bool s_split = false;
static int s_loaded_page = -1;    /* index of the page whose content is in memory */
static bool s_page_dirty = false; /* that page got value patches since it was loaded */

static void page_path(char *out, size_t out_sz, int rev, int index)
{
    snprintf(out, out_sz, OB_PAGES_DIR "/%d_%d.json", rev, index);
}

static esp_err_t write_page_text(int rev, int index, const char *text, size_t len);

static esp_err_t write_page_file(int rev, int index, const cJSON *page)
{
    char *text = cJSON_PrintUnformatted(page);
    if (text == NULL) {
        return ESP_ERR_NO_MEM;
    }
    esp_err_t err = write_page_text(rev, index, text, strlen(text));
    free(text);
    return err;
}

static esp_err_t write_page_text(int rev, int index, const char *text, size_t len)
{
    char path[48], tmp[56];
    page_path(path, sizeof(path), rev, index);
    snprintf(tmp, sizeof(tmp), "%s.tmp", path);
    mkdir(OB_PAGES_DIR, 0755);
    esp_err_t err = ESP_FAIL;
    FILE *f = fopen(tmp, "wb");
    if (f != NULL) {
        bool ok = (fwrite(text, 1, len, f) == len);
        ok = (fclose(f) == 0) && ok;
        if (ok && rename(tmp, path) == 0) {
            err = ESP_OK;
        } else {
            remove(tmp);
        }
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Failed writing %s", path);
    }
    return err;
}

static cJSON *read_page_file(int rev, int index)
{
    char path[48];
    page_path(path, sizeof(path), rev, index);
    FILE *f = fopen(path, "rb");
    if (f == NULL) {
        return NULL;
    }
    cJSON *page = NULL;
    if (fseek(f, 0, SEEK_END) == 0) {
        long size = ftell(f);
        if (size > 0 && size < 128 * 1024 && fseek(f, 0, SEEK_SET) == 0) {
            char *text = malloc((size_t)size);
            if (text != NULL && fread(text, 1, (size_t)size, f) == (size_t)size) {
                page = cJSON_ParseWithLength(text, (size_t)size);
            }
            free(text);
        }
    }
    fclose(f);
    if (page != NULL && !cJSON_IsObject(page)) {
        cJSON_Delete(page);
        page = NULL;
    }
    return page;
}

static bool page_file_exists(int rev, int index)
{
    char path[48];
    page_path(path, sizeof(path), rev, index);
    struct stat st;
    return stat(path, &st) == 0 && st.st_size > 0;
}

/* Remove page files of other layout revisions. */
static void prune_page_files(int keep_rev)
{
    char prefix[16];
    int plen = snprintf(prefix, sizeof(prefix), "%d_", keep_rev);
    DIR *dir = opendir(OB_PAGES_DIR);
    if (dir == NULL) {
        return;
    }
    struct dirent *ent;
    while ((ent = readdir(dir)) != NULL) {
        if (ent->d_name[0] == '.' || strncmp(ent->d_name, prefix, (size_t)plen) == 0) {
            continue;
        }
        char path[300];
        snprintf(path, sizeof(path), OB_PAGES_DIR "/%s", ent->d_name);
        remove(path);
    }
    closedir(dir);
}

esp_err_t ob_config_store_page(int rev, int index, const cJSON *page)
{
    if (rev <= 0 || index < 0 || !cJSON_IsObject(page)) {
        return ESP_ERR_INVALID_ARG;
    }
    return write_page_file(rev, index, page);
}

esp_err_t ob_config_store_page_text(int rev, int index, const char *text, size_t len)
{
    if (rev <= 0 || index < 0 || text == NULL || len < 2 || text[0] != '{') {
        return ESP_ERR_INVALID_ARG;
    }
    return write_page_text(rev, index, text, len);
}

/* Only id and name stay in memory for a page that is not visible. */
static cJSON *make_page_stub(const cJSON *page)
{
    cJSON *stub = cJSON_CreateObject();
    if (stub == NULL) {
        return NULL;
    }
    static const char *const keep[] = {"id", "name"};
    for (size_t i = 0; i < sizeof(keep) / sizeof(keep[0]); i++) {
        const cJSON *item = cJSON_GetObjectItemCaseSensitive(page, keep[i]);
        if (cJSON_IsString(item) && item->valuestring != NULL) {
            cJSON_AddStringToObject(stub, keep[i], item->valuestring);
        }
    }
    return stub;
}

bool ob_config_activate_page(int page_idx)
{
    bool changed = false;
    if (!ob_config_lock()) {
        return false;
    }
    cJSON *pages = s_split ? cJSON_GetObjectItemCaseSensitive(s_payload, "pages") : NULL;
    int count = cJSON_IsArray(pages) ? cJSON_GetArraySize(pages) : 0;
    if (page_idx >= 0 && page_idx < count && page_idx != s_loaded_page) {
        if (s_loaded_page >= 0 && s_loaded_page < count) {
            cJSON *old = cJSON_GetArrayItem(pages, s_loaded_page);
            if (s_page_dirty) {
                (void)write_page_file(s_config_rev, s_loaded_page, old);
            }
            cJSON *stub = make_page_stub(old);
            if (stub != NULL) {
                cJSON_ReplaceItemInArray(pages, s_loaded_page, stub);
            }
        }
        s_loaded_page = -1;
        s_page_dirty = false;
        cJSON *page = read_page_file(s_config_rev, page_idx);
        if (page != NULL) {
            cJSON_ReplaceItemInArray(pages, page_idx, page);
            s_loaded_page = page_idx;
            changed = true;
        } else {
            ESP_LOGE(TAG, "Page %d of layout %d is missing in flash", page_idx, s_config_rev);
        }
    }
    ob_config_unlock();
    return changed;
}

#if CONFIG_SPIRAM
static void *psram_cjson_malloc(size_t sz)
{
    void *p = heap_caps_malloc(sz, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    return (p != NULL) ? p : malloc(sz);
}

static void psram_cjson_free(void *ptr)
{
    free(ptr);
}
#endif

esp_err_t ob_config_init(void)
{
    if (s_cfg_mutex == NULL) {
        s_cfg_mutex = xSemaphoreCreateMutex();
        if (s_cfg_mutex == NULL) {
            return ESP_ERR_NO_MEM;
        }
    }
#if CONFIG_SPIRAM
    cJSON_Hooks hooks = {
        .malloc_fn = psram_cjson_malloc,
        .free_fn = psram_cjson_free,
    };
    cJSON_InitHooks(&hooks);
    ESP_LOGI(TAG, "cJSON configured to allocate in PSRAM (V2)");
#endif
    return ESP_OK;
}

esp_err_t ob_config_set_json(const char *json_str, size_t len)
{
    if (json_str == NULL || len == 0) {
        return ESP_ERR_INVALID_ARG;
    }

    cJSON *parsed = cJSON_ParseWithLength(json_str, len);
    if (parsed == NULL) {
        ESP_LOGE(TAG, "Failed parsing ui.config JSON");
        return ESP_ERR_INVALID_ARG;
    }

    const cJSON *payload = cJSON_GetObjectItemCaseSensitive(parsed, "payload");
    if (!cJSON_IsObject(payload)) {
        payload = parsed;
    }

    const cJSON *rev = cJSON_GetObjectItemCaseSensitive(payload, "config_rev");
    int next_rev = cJSON_IsNumber(rev) ? rev->valueint : 1;

    /* A split layout is only adopted once every page it lists is in flash. */
    bool split = cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(payload, "split"));
    if (split) {
        const cJSON *pages = cJSON_GetObjectItemCaseSensitive(payload, "pages");
        int n = cJSON_IsArray(pages) ? cJSON_GetArraySize(pages) : 0;
        for (int i = 0; i < n; i++) {
            if (!page_file_exists(next_rev, i)) {
                ESP_LOGE(TAG, "Split ui.config rev %d rejected: page %d is not in flash", next_rev, i);
                cJSON_Delete(parsed);
                return ESP_ERR_NOT_FOUND;
            }
        }
    }

    if (xSemaphoreTake(s_cfg_mutex, pdMS_TO_TICKS(500)) != pdTRUE) {
        cJSON_Delete(parsed);
        return ESP_ERR_TIMEOUT;
    }

    if (s_root != NULL) {
        cJSON_Delete(s_root);
    }
    s_root = parsed;
    s_payload = payload;
    s_config_rev = next_rev;
    s_split = split;
    s_loaded_page = -1;
    s_page_dirty = false;
    xSemaphoreGive(s_cfg_mutex);

    ESP_LOGI(TAG, "Activated ui.config (config_rev=%d, pages=%d)",
             next_rev, ob_config_get_page_count());
    return ESP_OK;
}

void ob_config_prune_pages(void)
{
    if (s_split) {
        prune_page_files(s_config_rev);
    }
}

int ob_config_get_rev(void)
{
    return s_config_rev;
}

int ob_config_get_home_after_s(void)
{
    int seconds = 0;
    if (ob_config_lock()) {
        const cJSON *item = cJSON_GetObjectItemCaseSensitive(ob_config_get_global_locked(), "home_after_s");
        if (cJSON_IsNumber(item) && item->valueint > 0) {
            seconds = item->valueint;
        }
        ob_config_unlock();
    }
    return seconds;
}

bool ob_config_lock(void)
{
    return (s_cfg_mutex != NULL) && (xSemaphoreTake(s_cfg_mutex, pdMS_TO_TICKS(200)) == pdTRUE);
}

void ob_config_unlock(void)
{
    if (s_cfg_mutex != NULL) {
        xSemaphoreGive(s_cfg_mutex);
    }
}

const cJSON *ob_config_get_global_locked(void)
{
    if (s_payload == NULL) {
        return NULL;
    }
    return cJSON_GetObjectItemCaseSensitive(s_payload, "global");
}

const cJSON *ob_config_get_page_locked(int page_idx)
{
    if (s_payload == NULL || page_idx < 0) {
        return NULL;
    }
    const cJSON *pages = cJSON_GetObjectItemCaseSensitive(s_payload, "pages");
    if (!cJSON_IsArray(pages)) {
        return NULL;
    }
    return cJSON_GetArrayItem(pages, page_idx);
}

int ob_config_get_page_count(void)
{
    int count = 0;
    if (ob_config_lock()) {
        if (s_payload != NULL) {
            const cJSON *pages = cJSON_GetObjectItemCaseSensitive(s_payload, "pages");
            if (cJSON_IsArray(pages)) {
                count = cJSON_GetArraySize(pages);
            }
        }
        ob_config_unlock();
    }
    return count;
}

int ob_config_find_page_index(const char *page_id)
{
    if (page_id == NULL) {
        return -1;
    }
    int found = -1;
    if (ob_config_lock()) {
        if (s_payload != NULL) {
            const cJSON *pages = cJSON_GetObjectItemCaseSensitive(s_payload, "pages");
            int n = cJSON_IsArray(pages) ? cJSON_GetArraySize(pages) : 0;
            for (int i = 0; i < n; i++) {
                const cJSON *p = cJSON_GetArrayItem(pages, i);
                const cJSON *id = cJSON_GetObjectItemCaseSensitive(p, "id");
                if (cJSON_IsString(id) && id->valuestring != NULL && strcmp(id->valuestring, page_id) == 0) {
                    found = i;
                    break;
                }
            }
            if (found < 0) {
                for (int i = 0; i < n; i++) {
                    const cJSON *p = cJSON_GetArrayItem(pages, i);
                    const cJSON *nm = cJSON_GetObjectItemCaseSensitive(p, "name");
                    if (cJSON_IsString(nm) && nm->valuestring != NULL && strcmp(nm->valuestring, page_id) == 0) {
                        found = i;
                        break;
                    }
                }
            }
        }
        ob_config_unlock();
    }
    return found;
}

bool ob_config_get_page_id(int page_idx, char *out_id, size_t out_sz)
{
    if (out_id == NULL || out_sz == 0) {
        return false;
    }
    out_id[0] = '\0';
    bool ok = false;
    if (ob_config_lock()) {
        const cJSON *p = ob_config_get_page_locked(page_idx);
        const cJSON *id = cJSON_GetObjectItemCaseSensitive(p, "id");
        if (cJSON_IsString(id) && id->valuestring != NULL) {
            snprintf(out_id, out_sz, "%s", id->valuestring);
            ok = true;
        }
        ob_config_unlock();
    }
    return ok;
}

bool ob_config_get_page_name_locked(int page_idx, char *out_name, size_t out_sz)
{
    if (out_name == NULL || out_sz == 0) {
        return false;
    }
    out_name[0] = '\0';
    const cJSON *p = ob_config_get_page_locked(page_idx);
    if (p == NULL) {
        return false;
    }
    const cJSON *nm = cJSON_GetObjectItemCaseSensitive(p, "name");
    if (cJSON_IsString(nm) && nm->valuestring != NULL && nm->valuestring[0] != '\0') {
        snprintf(out_name, out_sz, "%s", nm->valuestring);
        return true;
    }
    const cJSON *id = cJSON_GetObjectItemCaseSensitive(p, "id");
    if (cJSON_IsString(id) && id->valuestring != NULL && id->valuestring[0] != '\0') {
        snprintf(out_name, out_sz, "%s", id->valuestring);
        return true;
    }
    return false;
}

bool ob_config_get_page_name(int page_idx, char *out_name, size_t out_sz)
{
    if (out_name == NULL || out_sz == 0) {
        return false;
    }
    out_name[0] = '\0';
    bool ok = false;
    if (ob_config_lock()) {
        ok = ob_config_get_page_name_locked(page_idx, out_name, out_sz);
        ob_config_unlock();
    }
    return ok;
}

const cJSON *ob_config_resolve_bar_locked(int page_idx, const char *slot_name)
{
    if (slot_name == NULL) {
        return NULL;
    }
    const cJSON *page = ob_config_get_page_locked(page_idx);
    if (page != NULL) {
        const cJSON *p_bars = cJSON_GetObjectItemCaseSensitive(page, "bars");
        if (cJSON_IsObject(p_bars) && cJSON_HasObjectItem(p_bars, slot_name)) {
            const cJSON *slot = cJSON_GetObjectItemCaseSensitive(p_bars, slot_name);
            /* Explicit null in page.bars blanks an inherited global slot. */
            if (cJSON_IsNull(slot)) {
                return NULL;
            }
            return cJSON_IsObject(slot) ? slot : NULL;
        }
    }
    const cJSON *global = ob_config_get_global_locked();
    const cJSON *g_bars = cJSON_GetObjectItemCaseSensitive(global, "bars");
    const cJSON *g_slot = cJSON_GetObjectItemCaseSensitive(g_bars, slot_name);
    return cJSON_IsObject(g_slot) ? g_slot : NULL;
}

const cJSON *ob_config_resolve_button_locked(
    int page_idx,
    const char *slot_name,
    const char *gesture)
{
    if (slot_name == NULL || gesture == NULL) {
        return NULL;
    }
    const cJSON *page = ob_config_get_page_locked(page_idx);
    if (page != NULL) {
        const cJSON *p_btns = cJSON_GetObjectItemCaseSensitive(page, "buttons");
        const cJSON *p_slot = cJSON_GetObjectItemCaseSensitive(p_btns, slot_name);
        const cJSON *p_act = cJSON_GetObjectItemCaseSensitive(p_slot, gesture);
        if (cJSON_IsObject(p_act)) {
            return p_act;
        }
    }
    const cJSON *global = ob_config_get_global_locked();
    const cJSON *g_btns = cJSON_GetObjectItemCaseSensitive(global, "buttons");
    const cJSON *g_slot = cJSON_GetObjectItemCaseSensitive(g_btns, slot_name);
    const cJSON *g_act = cJSON_GetObjectItemCaseSensitive(g_slot, gesture);
    return cJSON_IsObject(g_act) ? g_act : NULL;
}

void ob_config_slot_name(uint8_t slot_idx, ob_btn_side_t side, char *out_name, size_t out_sz)
{
    if (slot_idx == 0) {
        snprintf(out_name, out_sz, "%s", (side == OB_BTN_SIDE_LEFT) ? "main_l" : "main_r");
    } else {
        snprintf(out_name, out_sz, "bar%u_%s", slot_idx, (side == OB_BTN_SIDE_LEFT) ? "l" : "r");
    }
}

bool ob_config_has_double_binding(int page_idx, uint8_t slot_idx, ob_btn_side_t side)
{
    char slot_name[16];
    ob_config_slot_name(slot_idx, side, slot_name, sizeof(slot_name));
    bool bound = false;
    if (ob_config_lock()) {
        bound = (ob_config_resolve_button_locked(page_idx, slot_name, "double") != NULL);
        ob_config_unlock();
    }
    return bound;
}

bool ob_config_parse_hex_color(const char *hex, lv_color_t *out_lv, ob_rgb_t *out_rgb)
{
    if (hex == NULL) {
        return false;
    }
    if (hex[0] == '#') {
        hex++;
    }
    if (strlen(hex) != 6) {
        return false;
    }
    char *end = NULL;
    unsigned long rgb = strtoul(hex, &end, 16);
    if (end == NULL || *end != '\0') {
        return false;
    }
    uint8_t r = (uint8_t)((rgb >> 16) & 0xFFU);
    uint8_t g = (uint8_t)((rgb >> 8) & 0xFFU);
    uint8_t b = (uint8_t)(rgb & 0xFFU);
    if (out_lv != NULL) {
        *out_lv = lv_color_make(r, g, b);
    }
    if (out_rgb != NULL) {
        out_rgb->r = r;
        out_rgb->g = g;
        out_rgb->b = b;
    }
    return true;
}

uint32_t ob_config_resolve_leds(int page_idx, ob_rgb_t out_leds[OB_WS2812_LED_COUNT])
{
    uint32_t from_layout = 0;
    for (uint8_t i = 0; i < OB_WS2812_LED_COUNT; i++) {
        out_leds[i] = (ob_rgb_t){0, 0, 0};
        ws2812_get_led(i, &out_leds[i]);
    }
    if (!ob_config_lock()) {
        return 0;
    }

    const cJSON *global = ob_config_get_global_locked();
    const cJSON *g_leds = cJSON_GetObjectItemCaseSensitive(global, "leds");
    const cJSON *page = ob_config_get_page_locked(page_idx);
    const cJSON *p_leds = cJSON_GetObjectItemCaseSensitive(page, "leds");

    for (uint8_t i = 0; i < OB_WS2812_LED_COUNT; i++) {
        char key[4];
        snprintf(key, sizeof(key), "%u", i);
        const cJSON *item = cJSON_GetObjectItemCaseSensitive(p_leds, key);
        if (!cJSON_IsString(item)) {
            item = cJSON_GetObjectItemCaseSensitive(g_leds, key);
        }
        if (cJSON_IsString(item) && item->valuestring != NULL) {
            if (ob_config_parse_hex_color(item->valuestring, NULL, &out_leds[i])) {
                from_layout |= (1UL << i);
            }
        }
    }
    ob_config_unlock();
    return from_layout;
}

void ob_config_get_brightness(ob_brightness_cfg_t *out_cfg)
{
    if (out_cfg == NULL) {
        return;
    }
    *out_cfg = (ob_brightness_cfg_t){
        .main_pct = 85,
        .bars_pct = 70,
        .idle_timeout_s = 0,
        .main_dim_pct = 15,
        .bars_dim_pct = 10,
        .led_idle_scale = 0.0f,
        .wake_consumes_press = false,
        .dim_from_h = -1,
        .dim_to_h = -1,
    };

    if (!ob_config_lock()) {
        return;
    }
    const cJSON *global = ob_config_get_global_locked();
    const cJSON *br = cJSON_GetObjectItemCaseSensitive(global, "brightness");
    if (cJSON_IsObject(br)) {
        const cJSON *v;
        if (cJSON_IsNumber((v = cJSON_GetObjectItemCaseSensitive(br, "main")))) out_cfg->main_pct = (uint8_t)v->valueint;
        if (cJSON_IsNumber((v = cJSON_GetObjectItemCaseSensitive(br, "bars")))) out_cfg->bars_pct = (uint8_t)v->valueint;
        if (cJSON_IsNumber((v = cJSON_GetObjectItemCaseSensitive(br, "idle_timeout_s")))) out_cfg->idle_timeout_s = (uint16_t)v->valueint;
        if (cJSON_IsNumber((v = cJSON_GetObjectItemCaseSensitive(br, "main_dim")))) out_cfg->main_dim_pct = (uint8_t)v->valueint;
        if (cJSON_IsNumber((v = cJSON_GetObjectItemCaseSensitive(br, "bars_dim")))) out_cfg->bars_dim_pct = (uint8_t)v->valueint;
        if (cJSON_IsNumber((v = cJSON_GetObjectItemCaseSensitive(br, "led_idle_scale")))) out_cfg->led_idle_scale = (float)v->valuedouble;
        if (cJSON_IsBool((v = cJSON_GetObjectItemCaseSensitive(br, "wake_consumes_press")))) out_cfg->wake_consumes_press = cJSON_IsTrue(v);
        const cJSON *from = cJSON_GetObjectItemCaseSensitive(br, "dim_from_h");
        const cJSON *to = cJSON_GetObjectItemCaseSensitive(br, "dim_to_h");
        if (cJSON_IsNumber(from) && cJSON_IsNumber(to) && from->valueint >= 0 && from->valueint < 24 &&
            to->valueint >= 0 && to->valueint < 24) {
            out_cfg->dim_from_h = (int8_t)from->valueint;
            out_cfg->dim_to_h = (int8_t)to->valueint;
        }
    }
    ob_config_unlock();
}

static void add_unique_icon(const char *id, char out_ids[][33], size_t *count, size_t max_ids)
{
    if (id == NULL || id[0] == '\0' || *count >= max_ids) {
        return;
    }
    for (size_t i = 0; i < *count; i++) {
        if (strcmp(out_ids[i], id) == 0) {
            return;
        }
    }
    snprintf(out_ids[*count], 33, "%s", id);
    (*count)++;
}

static void collect_layer_widget_icons(const cJSON *layer, char out_ids[][33], size_t *count, size_t max_ids)
{
    const cJSON *main_obj = cJSON_GetObjectItemCaseSensitive(layer, "main");
    const cJSON *widgets = cJSON_GetObjectItemCaseSensitive(main_obj, "widgets");
    int n = cJSON_IsArray(widgets) ? cJSON_GetArraySize(widgets) : 0;
    for (int i = 0; i < n; i++) {
        const cJSON *w = cJSON_GetArrayItem(widgets, i);
        const cJSON *icon = cJSON_GetObjectItemCaseSensitive(w, "icon");
        if (cJSON_IsString(icon) && icon->valuestring != NULL) {
            add_unique_icon(icon->valuestring, out_ids, count, max_ids);
        }

        const cJSON *type = cJSON_GetObjectItemCaseSensitive(w, "type");
        if (cJSON_IsString(type) && type->valuestring != NULL &&
            strcmp(type->valuestring, "media_player") == 0) {
            const cJSON *show_cover = cJSON_GetObjectItemCaseSensitive(w, "show_cover");
            if (!cJSON_IsFalse(show_cover)) {
                const cJSON *cover_id = cJSON_GetObjectItemCaseSensitive(w, "cover_asset_id");
                const char *cid = (cJSON_IsString(cover_id) && cover_id->valuestring && cover_id->valuestring[0])
                                      ? cover_id->valuestring
                                      : "media_cover_active";
                add_unique_icon(cid, out_ids, count, max_ids);
            }
            const cJSON *state_icons = cJSON_GetObjectItemCaseSensitive(w, "state_icons");
            if (cJSON_IsObject(state_icons)) {
                const cJSON *si = NULL;
                cJSON_ArrayForEach(si, state_icons) {
                    if (cJSON_IsString(si) && si->valuestring != NULL) {
                        add_unique_icon(si->valuestring, out_ids, count, max_ids);
                    }
                }
            }
        }
    }
}

size_t ob_config_collect_page_icons(int page_idx, char out_ids[][33], size_t max_ids)
{
    size_t count = 0;
    if (!ob_config_lock()) {
        return 0;
    }

    const cJSON *global = ob_config_get_global_locked();
    const cJSON *page = ob_config_get_page_locked(page_idx);
    if (global != NULL) {
        collect_layer_widget_icons(global, out_ids, &count, max_ids);
    }
    if (page != NULL) {
        collect_layer_widget_icons(page, out_ids, &count, max_ids);
    }

    for (uint8_t bar = 1; bar <= 3; bar++) {
        for (uint8_t s = 0; s < 2; s++) {
            char slot_name[16];
            ob_config_slot_name(bar, (s == 0) ? OB_BTN_SIDE_LEFT : OB_BTN_SIDE_RIGHT, slot_name, sizeof(slot_name));
            const cJSON *slot_cfg = ob_config_resolve_bar_locked(page_idx, slot_name);
            const cJSON *icon = cJSON_GetObjectItemCaseSensitive(slot_cfg, "icon");
            if (cJSON_IsString(icon) && icon->valuestring != NULL) {
                add_unique_icon(icon->valuestring, out_ids, &count, max_ids);
            }
            const cJSON *alt_icons = cJSON_GetObjectItemCaseSensitive(slot_cfg, "alt_icons");
            if (cJSON_IsArray(alt_icons)) {
                int an = cJSON_GetArraySize(alt_icons);
                for (int ai = 0; ai < an; ai++) {
                    const cJSON *aitem = cJSON_GetArrayItem(alt_icons, ai);
                    if (cJSON_IsString(aitem) && aitem->valuestring != NULL) {
                        add_unique_icon(aitem->valuestring, out_ids, &count, max_ids);
                    }
                }
            }
        }
    }

    ob_config_unlock();
    return count;
}

static cJSON *find_layer_locked(const char *page_id)
{
    if (s_payload == NULL) {
        return NULL;
    }
    if (page_id == NULL || strcmp(page_id, "global") == 0) {
        return cJSON_GetObjectItemCaseSensitive(s_payload, "global");
    }
    cJSON *pages = cJSON_GetObjectItemCaseSensitive(s_payload, "pages");
    int n = cJSON_IsArray(pages) ? cJSON_GetArraySize(pages) : 0;
    for (int i = 0; i < n; i++) {
        cJSON *p = cJSON_GetArrayItem(pages, i);
        const cJSON *id = cJSON_GetObjectItemCaseSensitive(p, "id");
        if (cJSON_IsString(id) && id->valuestring != NULL && strcmp(id->valuestring, page_id) == 0) {
            return p;
        }
    }
    return NULL;
}

/* A patched page of a split layout must be written back before it leaves memory. */
static void mark_dirty_locked(const cJSON *layer)
{
    if (!s_split || layer == NULL || s_loaded_page < 0) {
        return;
    }
    const cJSON *pages = cJSON_GetObjectItemCaseSensitive(s_payload, "pages");
    if (cJSON_GetArrayItem(pages, s_loaded_page) == layer) {
        s_page_dirty = true;
    }
}

static void replace_or_add_json_item(cJSON *obj, const char *key, cJSON *item)
{
    if (obj == NULL || key == NULL || item == NULL) {
        cJSON_Delete(item);
        return;
    }
    if (cJSON_HasObjectItem(obj, key)) {
        cJSON_ReplaceItemInObjectCaseSensitive(obj, key, item);
    } else {
        cJSON_AddItemToObject(obj, key, item);
    }
}

static void merge_patched_field(
    cJSON *target_obj,
    const char *key,
    const cJSON *val,
    bool is_text_field)
{
    if (target_obj == NULL || key == NULL || val == NULL) {
        return;
    }

    cJSON *existing = cJSON_GetObjectItemCaseSensitive(target_obj, key);
    if (is_text_field && cJSON_IsObject(existing)) {
        if (cJSON_IsString(val) && val->valuestring != NULL) {
            replace_or_add_json_item(existing, "text", cJSON_CreateString(val->valuestring));
            return;
        }
        if (cJSON_IsNumber(val)) {
            char num_buf[32];
            snprintf(num_buf, sizeof(num_buf), "%g", val->valuedouble);
            replace_or_add_json_item(existing, "text", cJSON_CreateString(num_buf));
            return;
        }
        if (cJSON_IsObject(val)) {
            const cJSON *sub = NULL;
            cJSON_ArrayForEach(sub, val) {
                if (sub->string == NULL) {
                    continue;
                }
                cJSON *dup_sub = cJSON_Duplicate(sub, true);
                if (dup_sub != NULL) {
                    replace_or_add_json_item(existing, sub->string, dup_sub);
                }
            }
            return;
        }
    }

    cJSON *dup = cJSON_Duplicate(val, true);
    if (dup == NULL) {
        return;
    }

    /* When a label's plain-string "text" becomes a partial styled object, preserve top-level typography. */
    if (is_text_field && strcmp(key, "text") == 0 && cJSON_IsObject(dup) && !cJSON_IsObject(existing)) {
        static const char *const k_typo_keys[] = {"font", "size", "color"};
        for (size_t i = 0; i < sizeof(k_typo_keys) / sizeof(k_typo_keys[0]); i++) {
            const char *tk = k_typo_keys[i];
            if (!cJSON_HasObjectItem(dup, tk)) {
                const cJSON *orig = cJSON_GetObjectItemCaseSensitive(target_obj, tk);
                if (orig != NULL) {
                    cJSON *orig_dup = cJSON_Duplicate(orig, true);
                    if (orig_dup != NULL) {
                        cJSON_AddItemToObject(dup, tk, orig_dup);
                    }
                }
            }
        }
    }

    replace_or_add_json_item(target_obj, key, dup);
}

void ob_config_patch_bar_slot(const char *page_id, const char *slot_name, const cJSON *patch_obj)
{
    if (slot_name == NULL || !cJSON_IsObject(patch_obj) || !ob_config_lock()) {
        return;
    }

    cJSON *layer = find_layer_locked(page_id);
    mark_dirty_locked(layer);
    cJSON *bars = cJSON_GetObjectItemCaseSensitive(layer, "bars");
    cJSON *slot_obj = cJSON_GetObjectItemCaseSensitive(bars, slot_name);
    if (cJSON_IsObject(slot_obj)) {
        static const char *const k_patch_keys[] = {"icon", "icon_color", "bg", "label", "sub"};
        for (size_t k = 0; k < sizeof(k_patch_keys) / sizeof(k_patch_keys[0]); k++) {
            const char *key = k_patch_keys[k];
            const cJSON *val = cJSON_GetObjectItemCaseSensitive(patch_obj, key);
            if (val == NULL) {
                continue;
            }
            bool is_text = (strcmp(key, "label") == 0 || strcmp(key, "sub") == 0);
            merge_patched_field(slot_obj, key, val, is_text);
        }
    }

    ob_config_unlock();
}

void ob_config_patch_widget(const char *page_id, const char *widget_id, const cJSON *patch_obj)
{
    if (widget_id == NULL || !cJSON_IsObject(patch_obj) || !ob_config_lock()) {
        return;
    }

    cJSON *layer = find_layer_locked(page_id);
    mark_dirty_locked(layer);
    cJSON *main_obj = cJSON_GetObjectItemCaseSensitive(layer, "main");
    cJSON *widgets = cJSON_GetObjectItemCaseSensitive(main_obj, "widgets");
    int n = cJSON_IsArray(widgets) ? cJSON_GetArraySize(widgets) : 0;

    cJSON *target = NULL;
    for (int i = 0; i < n; i++) {
        cJSON *w = cJSON_GetArrayItem(widgets, i);
        const cJSON *id = cJSON_GetObjectItemCaseSensitive(w, "id");
        if (cJSON_IsString(id) && id->valuestring != NULL && strcmp(id->valuestring, widget_id) == 0) {
            target = w;
            break;
        }
    }

    if (cJSON_IsObject(target)) {
        const cJSON *type_j = cJSON_GetObjectItemCaseSensitive(target, "type");
        bool is_media = cJSON_IsString(type_j) && type_j->valuestring != NULL &&
                        strcmp(type_j->valuestring, "media_player") == 0;

        const cJSON *val = NULL;
        cJSON_ArrayForEach(val, patch_obj) {
            const char *k = val->string;
            if (k == NULL || strcmp(k, "id") == 0 || strcmp(k, "type") == 0) {
                continue;
            }
            if (is_media) {
                if (strcmp(k, "media_title") == 0) {
                    if (cJSON_HasObjectItem(patch_obj, "title")) continue;
                    k = "title";
                } else if (strcmp(k, "media_artist") == 0) {
                    if (cJSON_HasObjectItem(patch_obj, "artist")) continue;
                    k = "artist";
                } else if (strcmp(k, "media_album_name") == 0) {
                    if (cJSON_HasObjectItem(patch_obj, "album")) continue;
                    k = "album";
                } else if (strcmp(k, "state_icon") == 0) {
                    if (cJSON_HasObjectItem(patch_obj, "icon")) continue;
                    k = "icon";
                } else if (strcmp(k, "cover") == 0 || strcmp(k, "cover_asset") == 0) {
                    if (cJSON_HasObjectItem(patch_obj, "cover_asset_id")) continue;
                    k = "cover_asset_id";
                }
            }

            bool is_text = (strcmp(k, "label") == 0 || strcmp(k, "value") == 0 ||
                            strcmp(k, "unit") == 0 || strcmp(k, "text") == 0 ||
                            strcmp(k, "state") == 0 || strcmp(k, "title") == 0 ||
                            strcmp(k, "artist") == 0 || strcmp(k, "album") == 0);
            merge_patched_field(target, k, val, is_text);
        }
    }

    ob_config_unlock();
}
