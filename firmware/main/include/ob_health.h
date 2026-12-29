#pragma once

#include <stdbool.h>
#include "cJSON.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Read the reset reason and the reason our own watchdog stored before the last restart.
 *        Call once, early in app_main.
 */
void ob_health_init(void);

/**
 * @brief Start the supervisor task: restarts the panel when the network, the server link or the
 *        heap stay bad for too long, and sends device.health once a minute.
 */
void ob_health_start(bool provisioned);

/**
 * @brief Store a reason that survives the restart, then restart.
 */
void ob_health_restart(const char *reason);

/**
 * @brief Add reset reason, watchdog reason, uptime and heap figures to a JSON object.
 */
void ob_health_fill_json(cJSON *obj);

#ifdef __cplusplus
}
#endif
