/*
 * The core's own HTTP server, helper_http.h over lwIP's BSD sockets, on every
 * platform: LibreTiny's WebServer reads a body whole into a String before any
 * handler runs, so a binary one is cut at its first NUL and none can be
 * refused before it is read; and on ESP-IDF it is far smaller than
 * esp_http_server, whose answers it gives (helper_http_sockets.c says how).
 */
#ifndef HELPER_HTTP_SOCKETS_H
#define HELPER_HTTP_SOCKETS_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "helper_http.h"

/* `routes` served on `port` (0: any free one, as the host tests take), one
 * connection at a time, on a task of its own (plat_task): false where it
 * could not listen. */
bool hs_start(const hp_route *routes, size_t count, uint16_t port);
/* The port it listens on, once started. */
uint16_t hs_port(void);

#endif
