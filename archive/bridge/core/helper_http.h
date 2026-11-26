/*
 * The requests the helper's core answers, as each platform's HTTP server
 * hands them over: the core's handlers name no server of their own.  On
 * ESP-IDF each call is its esp_http_server counterpart
 * (espidf/main/platform_espidf.c); on LibreTiny, the core's own server over
 * lwIP's sockets (helper_http_sockets.c).
 */
#ifndef HELPER_HTTP_H
#define HELPER_HTTP_H

#include <stdbool.h>
#include <stddef.h>

/* One request and its answer, as the server holds them. */
typedef struct hp_req hp_req;

/* hp_recv's answer where nothing came within the server's receive timeout. */
#define HP_TIMEOUT (-3)

/* The query after "?", whole: 0, or -1 where there is none or it does not
 * fit `room` (then truncated). */
int hp_query(hp_req *req, char *text, size_t room);
/* The body's length, from its Content-Length. */
size_t hp_body_length(hp_req *req);
/* Up to `length` bytes of the body: how many came, HP_TIMEOUT, or 0 or less
 * where the connection ended. */
int hp_recv(hp_req *req, void *data, size_t length);

/* The answer's status line ("409 Conflict"), type and a header, each kept by
 * pointer until the answer goes: set before it is sent. */
void hp_status(hp_req *req, const char *status);
void hp_type(hp_req *req, const char *type);
void hp_header(hp_req *req, const char *name, const char *value);
/* The whole answer at once; or in chunks, ended by hp_chunk(req, NULL, 0):
 * a chunk of no bytes, whatever `data`, ends it, as HTTP's chunked encoding
 * and ESP-IDF's server take one.  0 once sent, other than 0 where it could
 * not be. */
int hp_send(hp_req *req, const void *data, size_t length);
int hp_chunk(hp_req *req, const void *data, size_t length);

/* A handler: 0 once it has answered, other than 0 for the server to close
 * the connection, as where an answer sent in chunks broke off. */
typedef int (*hp_handler)(hp_req *req);

typedef struct {
    const char *uri;
    bool post; /* POST, or GET */
    hp_handler handler;
} hp_route;

#endif
