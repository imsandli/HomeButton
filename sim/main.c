/* Renders a ui.config with the firmware's own UI code and writes what each display shows.
 *
 *   sim <ui.config.json | split.json> <icons dir> <output file> [page id] [bars]
 *
 * A file named split.json holds the messages of a split layout as a JSON list (ui.page_data for
 * every page, then the ui.config that lists them); they go through the same functions as on the
 * panel. SIM_PATCH=<ui.patch message> applies a value patch before paging through the pages.
 * SIM_WAIT_S=<seconds> waits on the requested page before the screenshot (return-to-start test).
 * SIM_OFFLINE=1 leaves the server link down (with SIM_WAIT_S=21 the keys show "offline").
 * SIM_PRESS=<bar><l|r>, e.g. 1r, presses a key just before the screenshot (press feedback).
 *
 * icons dir holds OBIC frames (<asset id>.obic) as the server would send them. The output is the
 * panel's screenshot stream: per flushed area one JSON line and the raw RGB565 pixels.
 */
#include <dirent.h>
#include <malloc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "lvgl.h"
#include "ob_config.h"
#include "ob_storage.h"
#include "ob_ui.h"

extern FILE *sim_shot_file;
extern volatile int sim_shot_done;
extern int sim_verbose;

static char *read_file(const char *path, size_t *len)
{
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    char *buf = malloc((size_t)n + 1);
    *len = fread(buf, 1, (size_t)n, f);
    buf[*len] = '\0';
    fclose(f);
    return buf;
}

int main(int argc, char **argv)
{
    if (argc < 4) {
        fprintf(stderr, "usage: sim <ui.config.json> <icons dir> <output> [page id] [bars]\n");
        return 2;
    }
    sim_verbose = getenv("SIM_VERBOSE") != NULL;
    ESP_ERROR_CHECK(ob_config_init());
    ESP_ERROR_CHECK(ob_storage_init());
    unsigned heap_start = (unsigned)mallinfo().uordblks;

    int icons = 0;
    DIR *dir = opendir(argv[2]);
    struct dirent *ent;
    while (dir && (ent = readdir(dir)) != NULL) {
        if (!strstr(ent->d_name, ".obic")) continue;
        char src[512];
        snprintf(src, sizeof(src), "%s/%s", argv[2], ent->d_name);
        size_t len = 0;
        char *frame = read_file(src, &len);
        if (frame == NULL || len <= OB_OBIC_HDR_LEN) { free(frame); continue; }
        const char *tmp = "/fs/sim_rx.tmp";
        FILE *out = fopen(tmp, "wb");
        fwrite(frame, 1, len, out);
        fclose(out);
        char asset[33] = {0};
        if (ob_storage_commit_obic_file(tmp, (const uint8_t *)frame, len, asset, sizeof(asset)) == ESP_OK) icons++;
        else fprintf(stderr, "icon rejected: %s\n", ent->d_name);
        free(frame);
    }
    if (dir) closedir(dir);

    unsigned heap_icons = (unsigned)mallinfo().uordblks;
    size_t len = 0;
    char *cfg = read_file(argv[1], &len);
    if (cfg == NULL) { fprintf(stderr, "cannot read %s\n", argv[1]); return 2; }
    if (strstr(argv[1], "split.json") != NULL) {
        cJSON *list = cJSON_ParseWithLength(cfg, len);
        const cJSON *msg = NULL;
        int accepted = 0;
        cJSON_ArrayForEach(msg, list) {
            const cJSON *type = cJSON_GetObjectItemCaseSensitive(msg, "type");
            const cJSON *payload = cJSON_GetObjectItemCaseSensitive(msg, "payload");
            if (!cJSON_IsString(type)) continue;
            if (strcmp(type->valuestring, "ui.page_data") == 0) {
                ob_config_store_page(cJSON_GetObjectItemCaseSensitive(payload, "rev")->valueint,
                                     cJSON_GetObjectItemCaseSensitive(payload, "index")->valueint,
                                     cJSON_GetObjectItemCaseSensitive(payload, "page"));
            } else if (strcmp(type->valuestring, "ui.config") == 0) {
                char *text = cJSON_PrintUnformatted(msg);
                accepted = (ob_config_set_json(text, strlen(text)) == ESP_OK);
                free(text);
            }
        }
        cJSON_Delete(list);
        if (!accepted) { fprintf(stderr, "firmware rejected the split config\n"); return 1; }
    } else if (ob_config_set_json(cfg, len) != ESP_OK) { fprintf(stderr, "firmware rejected the config\n"); return 1; }
    free(cfg);
    unsigned heap_config = (unsigned)mallinfo().uordblks;

    ob_mcp_topology_t topo = {0};
    topo.bar_count = (argc > 5) ? (uint8_t)atoi(argv[5]) : 2;
    topo.mcp_count = (uint8_t)(topo.bar_count + 1);
    topo.display_slot = 0;
    for (uint8_t i = 0; i < topo.bar_count; i++) topo.bar_slots[i] = (uint8_t)(i + 1);
    ob_ui_set_boot_context(true, "00:00:00:00:00:00", "000000000000");
    ESP_ERROR_CHECK(ob_ui_init(&topo));
    usleep(300 * 1000);
    const char *patch = getenv("SIM_PATCH");
    if (patch != NULL && patch[0]) {
        cJSON *p = cJSON_Parse(patch);
        if (p != NULL) ob_ui_post_patch(p);
        usleep(200 * 1000);
    }
    /* Visit every page once, as someone paging through would, so the peak covers all of them. */
    int page_count = ob_config_get_page_count();
    for (int i = 1; i <= page_count; i++) {
        ob_ui_post_page_switch(NULL, 1, false);
        usleep(150 * 1000);
    }
    if (argc > 4 && argv[4][0]) {
        ob_ui_post_page_switch(argv[4], 0, false);
        usleep(300 * 1000);
    }
    /* SIM_OFFLINE: the server goes away, and every failed reconnect reports it again (5 s apart). */
    bool offline = getenv("SIM_OFFLINE") != NULL;
    ob_ui_post_link_status(true);
    if (offline) ob_ui_post_link_status(false);
    usleep(200 * 1000);
    if (getenv("SIM_WAIT_S") != NULL) {
        double left = atof(getenv("SIM_WAIT_S"));
        for (; offline && left > 5.0; left -= 5.0) {
            usleep(5 * 1000 * 1000);
            ob_ui_post_link_status(false);
        }
        usleep((useconds_t)(left * 1000000.0));
    }

    const char *press = getenv("SIM_PRESS");
    if (press != NULL && press[0] && press[1]) {
        ob_ui_post_key_press((uint8_t)(press[0] - '0'), press[1] == 'r' ? OB_BTN_SIDE_RIGHT : OB_BTN_SIDE_LEFT);
        usleep(60 * 1000);
    }

    sim_shot_file = fopen(argv[3], "wb");
    if (!sim_shot_file) { fprintf(stderr, "cannot write %s\n", argv[3]); return 2; }
    ob_ui_post_screenshot();
    for (int i = 0; i < 100 && !sim_shot_done; i++) usleep(50 * 1000);
    fclose(sim_shot_file);

    lv_mem_monitor_t mon;
    lv_mem_monitor(&mon);
    /* lvgl_*: LVGL's own pool (objects, styles). The heap_* figures come out of the chip's general
     * heap on the panel: heap_icons = loading the icons, heap_config = the parsed layout (all
     * pages), heap_ui = what starting the UI and paging through added (queue, icon cache, LVGL). */
    struct mallinfo mi = mallinfo();
    printf("{\"bits\":%d,\"icons\":%d,\"pages\":%d,\"lvgl_heap_total\":%u,\"lvgl_heap_used\":%u,\"lvgl_heap_max_used\":%u,"
           "\"lvgl_heap_biggest_free\":%u,\"heap_icons\":%u,\"heap_config\":%u,\"heap_ui\":%u,\"config_bytes\":%u,\"shot\":%s}\n",
           (int)(sizeof(void *) * 8), icons, page_count, (unsigned)mon.total_size, (unsigned)(mon.total_size - mon.free_size),
           (unsigned)mon.max_used, (unsigned)mon.free_biggest_size, heap_icons - heap_start, heap_config - heap_icons,
           (unsigned)mi.uordblks - heap_config, (unsigned)len,
           sim_shot_done ? "true" : "false");
    return sim_shot_done ? 0 : 1;
}
