#pragma once
#include <stdbool.h>
#include <stddef.h>
#include "esp_err.h"
typedef struct {
    const char *base_path;
    const char *partition_label;
    void *partition;
    unsigned format_if_mount_failed : 1;
    unsigned read_only : 1;
    unsigned dont_mount : 1;
    unsigned grow_on_mount : 1;
} esp_vfs_littlefs_conf_t;
esp_err_t esp_vfs_littlefs_register(const esp_vfs_littlefs_conf_t *conf);
esp_err_t esp_littlefs_info(const char *label, size_t *total, size_t *used);
