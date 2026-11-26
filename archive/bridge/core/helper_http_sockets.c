/*
 * The core's own HTTP server (helper_http_sockets.h), answering as ESP-IDF's
 * esp_http_server answers the same handlers, the computer going by status
 * codes alone (helper_core.h):
 *
 * - One request at a time, on one task, as httpd runs every handler: no
 *   write can be under way beside another.  The listener and every
 *   connection waiting are watched at once (select), and a connection is
 *   taken only once its request's first bytes have come, so one that sends
 *   nothing holds up no other: it is closed once it has sent nothing for
 *   HEAD_WITHIN_S, or to make room for a new one past WAITING_MOST.
 * - A request's line and headers come within HEAD_WITHIN_S of their first
 *   bytes, all of them, or it is answered 408 as httpd answers a request
 *   that stops coming: one trickled a byte at a time holds the task no
 *   longer than that.
 * - Each connection's receive of a body and send wait at most TIMEOUT_S, as
 *   httpd's recv_wait_timeout and send_wait_timeout on ESP-IDF: a body that
 *   stops coming is HP_TIMEOUT to the core, which gives an upload up after
 *   UPLOAD_QUIET_TIMEOUTS, and a computer that stops reading ends the
 *   answer, never holding the one task for good.
 * - A handler that answers before reading the body - a refusal - has the rest
 *   read and dropped once it returns, as httpd_req_delete does, so the
 *   computer, still sending, gets the refusal whole rather than a connection
 *   reset: up to its Content-Length, but no further than DRAIN_MOST bytes of
 *   body (a whole write, WRITE_LIMIT) and no longer than DRAIN_WITHIN_S,
 *   then the connection is closed, so a body sent slowly or without end does
 *   not hold the task.
 * - An answer of known length goes with its Content-Length, one in chunks
 *   with chunked encoding, so a /flash cut short shows as a broken transfer;
 *   a handler that fails part way has its connection closed at once.
 * - Every answer says "Connection: close", and the computer closes first
 *   (within PEER_CLOSES_WITHIN_S, else this end does): the connection's
 *   TIME_WAIT is then the computer's, not the device's, whose lwIP keeps few.
 *
 * Its own refusals, of what never reaches a handler, are httpd's: 404 for a
 * path served by no route, 405 for one served for another method, 408 for a
 * request line and headers not whole in time, 431 for those past HEAD_MOST,
 * 501 for a body sent in chunks, 400 for one badly formed.
 */

#include "helper_http_sockets.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "lwip/sockets.h"

#include "helper_core.h"
#include "helper_log.h"
#include "helper_platform.h"

/* A request's line and headers, together: httpd's limits are 1024 bytes a
 * header (CONFIG_HTTPD_MAX_REQ_HDR_LEN) and 256 for the URI. */
#define HEAD_MOST 2048
#define HEADERS_MOST 4
/* Shorter in the host tests, which wait them out. */
#ifndef TIMEOUT_S
#define TIMEOUT_S 20
#endif
#ifndef PEER_CLOSES_WITHIN_S
#define PEER_CLOSES_WITHIN_S 2
#endif
#ifndef HEAD_WITHIN_S
#define HEAD_WITHIN_S 10
#endif
#ifndef DRAIN_WITHIN_S
#define DRAIN_WITHIN_S 10
#endif
/* A refused body read and dropped no further than a whole write
 * (helper_core.h's WRITE_LIMIT), the most the computer sends at once. */
#define DRAIN_MOST 0x10000
/* Connections held at once waiting for their first bytes: as many as
 * httpd's max_open_sockets less the one served and lwIP's own. */
#define WAITING_MOST 4
/* Every network the device is on; the host tests' loopback alone. */
#ifndef LISTEN_ON
#define LISTEN_ON INADDR_ANY
#endif
/* As httpd's task on ESP-IDF (platform_espidf.c's start_web_server). */
#define SERVER_STACK 8192
#define BACKLOG 4

struct hp_req {
    int socket;
    char head[HEAD_MOST + 1];
    /* head[0, used) came in; the body's next byte at head[body_at], those
     * before it given to the handler or the headers'. */
    size_t used, body_at;
    const char *query; /* NULL: none */
    size_t length, taken;
    const char *status, *type;
    const char *names[HEADERS_MOST], *values[HEADERS_MOST];
    int headers;
    bool begun, ended;
};

static const hp_route *s_routes;
static size_t s_route_count;
static int s_listener = -1;
static uint16_t s_port;
/* The one request: one at a time, and out of the server task's stack. */
static hp_req s_req;

static bool send_all(int socket, const void *data, size_t length)
{
    const char *at = data;
    while (length > 0) {
        int sent = lwip_send(socket, at, length, 0);
        if (sent <= 0) {
            return false;
        }
        at += sent;
        length -= (size_t)sent;
    }
    return true;
}

static void set_timeout(int socket, int seconds)
{
    struct timeval wait = {.tv_sec = seconds, .tv_usec = 0};
    lwip_setsockopt(socket, SOL_SOCKET, SO_RCVTIMEO, &wait, sizeof(wait));
    lwip_setsockopt(socket, SOL_SOCKET, SO_SNDTIMEO, &wait, sizeof(wait));
}

/* A receive that waits no later than `until` (plat_uptime_us): what came,
 * 0 where the connection ended, HP_TIMEOUT where nothing came in time, or
 * -1. */
static int recv_by(int socket, void *data, size_t length, int64_t until)
{
    const int64_t left = until - plat_uptime_us();
    if (left < 1000) {
        return HP_TIMEOUT;
    }
    struct timeval wait = {.tv_sec = (long)(left / 1000000), .tv_usec = (long)(left % 1000000)};
    lwip_setsockopt(socket, SOL_SOCKET, SO_RCVTIMEO, &wait, sizeof(wait));
    const int got = lwip_recv(socket, data, length, 0);
    if (got < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
        return HP_TIMEOUT;
    }
    return got;
}

/* ---- the request (helper_http.h) ---- */

int hp_query(hp_req *req, char *text, size_t room)
{
    if (req->query == NULL || room == 0) {
        return -1;
    }
    snprintf(text, room, "%s", req->query);
    return strlen(req->query) < room ? 0 : -1;
}

size_t hp_body_length(hp_req *req)
{
    return req->length;
}

int hp_recv(hp_req *req, void *data, size_t length)
{
    const size_t left = req->length - req->taken;
    length = length < left ? length : left;
    if (length == 0) {
        return 0;
    }
    const size_t buffered = req->used - req->body_at;
    if (buffered > 0) {
        const size_t given = length < buffered ? length : buffered;
        memcpy(data, req->head + req->body_at, given);
        req->body_at += given;
        req->taken += given;
        return (int)given;
    }
    const int got = lwip_recv(req->socket, data, length, 0);
    if (got > 0) {
        req->taken += (size_t)got;
        return got;
    }
    if (got < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
        return HP_TIMEOUT;
    }
    return got < 0 ? -1 : 0;
}

/* ---- the answer ---- */

void hp_status(hp_req *req, const char *status)
{
    req->status = status;
}

void hp_type(hp_req *req, const char *type)
{
    req->type = type;
}

void hp_header(hp_req *req, const char *name, const char *value)
{
    if (req->headers < HEADERS_MOST) {
        req->names[req->headers] = name;
        req->values[req->headers] = value;
        req->headers++;
    }
}

/* The status line and headers, the body's length given or chunked: in
 * httpd's order (its httpd_resp_send and httpd_resp_send_chunk), then
 * "Connection: close". */
static bool begin(hp_req *req, bool chunked, size_t length)
{
    char head[512];
    int used = snprintf(head, sizeof(head), "HTTP/1.1 %s\r\nContent-Type: %s\r\n", req->status, req->type);
    if (used > 0 && (size_t)used < sizeof(head)) {
        used += chunked ? snprintf(head + used, sizeof(head) - used, "Transfer-Encoding: chunked\r\n")
                        : snprintf(head + used, sizeof(head) - used, "Content-Length: %lu\r\n", (unsigned long)length);
    }
    for (int i = 0; i < req->headers && used > 0 && (size_t)used < sizeof(head); i++) {
        used += snprintf(head + used, sizeof(head) - used, "%s: %s\r\n", req->names[i], req->values[i]);
    }
    if (used > 0 && (size_t)used < sizeof(head)) {
        used += snprintf(head + used, sizeof(head) - used, "Connection: close\r\n\r\n");
    }
    req->begun = true;
    return used > 0 && (size_t)used < sizeof(head) && send_all(req->socket, head, (size_t)used);
}

int hp_send(hp_req *req, const void *data, size_t length)
{
    if (req->begun) {
        return -1;
    }
    req->ended = true;
    return begin(req, false, length) && send_all(req->socket, data, length) ? 0 : -1;
}

int hp_chunk(hp_req *req, const void *data, size_t length)
{
    if (req->ended || (!req->begun && !begin(req, true, 0))) {
        return -1;
    }
    char size[12];
    snprintf(size, sizeof(size), "%lx\r\n", (unsigned long)length);
    if (length == 0) {
        req->ended = true;
        return send_all(req->socket, "0\r\n\r\n", 5) ? 0 : -1;
    }
    return send_all(req->socket, size, strlen(size)) && send_all(req->socket, data, length) &&
                   send_all(req->socket, "\r\n", 2)
               ? 0
               : -1;
}

/* An answer of the server's own, of a request no handler takes. */
static void refuse(hp_req *req, const char *status, const char *text)
{
    req->status = status;
    req->type = "text/plain";
    hp_send(req, text, strlen(text));
}

/* ---- a connection ---- */

/* The request's line and headers read and taken apart, in place: false
 * where none came whole (the connection then closed with no answer), or one
 * was refused. */
static bool read_head(hp_req *req, const hp_route **route)
{
    const int64_t until = plat_uptime_us() + HEAD_WITHIN_S * 1000000LL;
    char *end = NULL;
    while (end == NULL) {
        if (req->used == HEAD_MOST) {
            refuse(req, "431 Request Header Fields Too Large", "Header fields are too long\n");
            return false;
        }
        const int got = recv_by(req->socket, req->head + req->used, HEAD_MOST - req->used, until);
        if (got == HP_TIMEOUT) {
            refuse(req, "408 Request Timeout", "Server closed this connection\n");
            return false;
        }
        if (got <= 0) {
            return false;
        }
        req->used += (size_t)got;
        req->head[req->used] = 0;
        end = strstr(req->head, "\r\n\r\n");
    }
    req->body_at = (size_t)(end - req->head) + 4;
    *end = 0;

    char *line_end = strstr(req->head, "\r\n");
    if (line_end == NULL) {
        line_end = end;
    }
    *line_end = 0;
    char *target = strchr(req->head, ' ');
    char *version = target != NULL ? strchr(target + 1, ' ') : NULL;
    if (version == NULL || strncmp(version + 1, "HTTP/1.", 7) != 0) {
        refuse(req, STATUS_MALFORMED, "Bad request syntax\n");
        return false;
    }
    *target++ = 0;
    *version = 0;
    char *query = strchr(target, '?');
    if (query != NULL) {
        *query++ = 0;
    }
    req->query = query;

    for (char *line = line_end < end ? line_end + 2 : end; line < end;) {
        char *next = strstr(line, "\r\n");
        if (next == NULL) {
            next = end;
        }
        *next = 0;
        char *colon = strchr(line, ':');
        if (colon != NULL) {
            *colon = 0;
            const char *value = colon + 1;
            while (*value == ' ' || *value == '\t') {
                value++;
            }
            if (strcasecmp(line, "Content-Length") == 0) {
                char *after = NULL;
                const unsigned long length = strtoul(value, &after, 10);
                if (after == value || (*after != 0 && *after != ' ')) {
                    refuse(req, STATUS_MALFORMED, "Bad request syntax\n");
                    return false;
                }
                req->length = length;
            } else if (strcasecmp(line, "Transfer-Encoding") == 0) {
                refuse(req, "501 Not Implemented", "Server does not support this operation\n");
                return false;
            }
        }
        line = next < end ? next + 2 : end;
    }

    const bool post = strcmp(req->head, "POST") == 0;
    bool known = false;
    for (size_t i = 0; i < s_route_count; i++) {
        if (strcmp(s_routes[i].uri, target) == 0) {
            known = true;
            if (s_routes[i].post == post && (post || strcmp(req->head, "GET") == 0)) {
                *route = &s_routes[i];
                return true;
            }
        }
    }
    if (known) {
        refuse(req, "405 Method Not Allowed", "Request method for this URI is not handled by server\n");
    } else {
        refuse(req, "404 Not Found", "This URI does not exist\n");
    }
    return false;
}

/* What is left of the body read and dropped, as far as its Content-Length,
 * as long as it keeps coming, and within DRAIN_MOST bytes and DRAIN_WITHIN_S:
 * true where it all came, false where the connection is to close at once. */
static bool drain(hp_req *req)
{
    const int64_t until = plat_uptime_us() + DRAIN_WITHIN_S * 1000000LL;
    char dropped[256];
    while (req->taken < req->length) {
        if (req->taken >= DRAIN_MOST) {
            return false;
        }
        const size_t buffered = req->used - req->body_at;
        if (buffered > 0) {
            hp_recv(req, dropped, sizeof(dropped));
            continue;
        }
        const size_t left = req->length - req->taken;
        const int got = recv_by(req->socket, dropped, left < sizeof(dropped) ? left : sizeof(dropped), until);
        if (got <= 0) {
            return false;
        }
        req->taken += (size_t)got;
    }
    return true;
}

/* The computer's close waited for, a moment, what it still sends dropped. */
static void await_close(int socket)
{
    const int64_t until = plat_uptime_us() + PEER_CLOSES_WITHIN_S * 1000000LL;
    char dropped[64];
    while (recv_by(socket, dropped, sizeof(dropped), until) > 0) {
    }
}

static void answer(int socket)
{
    hp_req *req = &s_req;
    memset(req, 0, sizeof(*req));
    req->socket = socket;
    req->status = "200 OK";
    req->type = "text/html";
    set_timeout(socket, TIMEOUT_S);

    const hp_route *route = NULL;
    const bool taken = read_head(req, &route);
    if (taken) {
        /* The body's receives wait TIMEOUT_S, not what read_head's deadline left. */
        set_timeout(socket, TIMEOUT_S);
    }
    if (taken && route->handler(req) != 0) {
        return; /* broken off: closed at once, the computer sees it so */
    }
    if ((taken || req->begun) && drain(req)) {
        await_close(socket);
    }
}

/* The connections accepted and not yet taken: each its socket (-1: none)
 * and since when it has waited. */
static struct {
    int socket;
    int64_t since;
} s_waiting[WAITING_MOST];

/* A connection accepted, in a free place, or the one waiting longest's,
 * which is closed: a new one is never turned away for idle ones. */
static void accepted(void)
{
    struct sockaddr_in from;
    socklen_t size = sizeof(from);
    const int socket = lwip_accept(s_listener, (struct sockaddr *)&from, &size);
    if (socket < 0) {
        plat_sleep_ms(100);
        return;
    }
    core_connection_opened();
    int place = 0;
    for (int i = 0; i < WAITING_MOST; i++) {
        if (s_waiting[i].socket < 0) {
            place = i;
            break;
        }
        if (s_waiting[i].since < s_waiting[place].since) {
            place = i;
        }
    }
    if (s_waiting[place].socket >= 0) {
        lwip_close(s_waiting[place].socket);
    }
    s_waiting[place].socket = socket;
    s_waiting[place].since = plat_uptime_us();
}

static void serve(void *unused)
{
    (void)unused;
    for (int i = 0; i < WAITING_MOST; i++) {
        s_waiting[i].socket = -1;
    }
    for (;;) {
        fd_set readable;
        FD_ZERO(&readable);
        FD_SET(s_listener, &readable);
        int most = s_listener;
        int64_t wake = plat_uptime_us() + HEAD_WITHIN_S * 1000000LL;
        for (int i = 0; i < WAITING_MOST; i++) {
            if (s_waiting[i].socket >= 0) {
                FD_SET(s_waiting[i].socket, &readable);
                most = s_waiting[i].socket > most ? s_waiting[i].socket : most;
                const int64_t gives_up = s_waiting[i].since + HEAD_WITHIN_S * 1000000LL;
                wake = gives_up < wake ? gives_up : wake;
            }
        }
        int64_t left = wake - plat_uptime_us();
        left = left > 0 ? left : 0;
        struct timeval wait = {.tv_sec = (long)(left / 1000000), .tv_usec = (long)(left % 1000000)};
        if (lwip_select(most + 1, &readable, NULL, NULL, &wait) < 0) {
            plat_sleep_ms(100);
            continue;
        }
        /* Each with its first bytes come taken in turn; the rest closed once
         * they have sent nothing for HEAD_WITHIN_S - but not after one has
         * been answered, which may have taken long: the next select says
         * whether they sent anything meanwhile. */
        bool answered = false;
        for (int i = 0; i < WAITING_MOST; i++) {
            const int socket = s_waiting[i].socket;
            if (socket < 0) {
                continue;
            }
            if (FD_ISSET(socket, &readable)) {
                s_waiting[i].socket = -1;
                answer(socket);
                lwip_close(socket);
                answered = true;
            } else if (!answered && plat_uptime_us() - s_waiting[i].since >= HEAD_WITHIN_S * 1000000LL) {
                s_waiting[i].socket = -1;
                lwip_close(socket);
            }
        }
        if (FD_ISSET(s_listener, &readable)) {
            accepted();
        }
    }
}

bool hs_start(const hp_route *routes, size_t count, uint16_t port)
{
    s_routes = routes;
    s_route_count = count;
    s_listener = lwip_socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (s_listener < 0) {
        log_error("no socket for the server (%d)", errno);
        return false;
    }
    const int reuse = 1;
    lwip_setsockopt(s_listener, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof(reuse));
    struct sockaddr_in address;
    memset(&address, 0, sizeof(address));
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(LISTEN_ON);
    address.sin_port = htons(port);
    socklen_t size = sizeof(address);
    if (lwip_bind(s_listener, (struct sockaddr *)&address, sizeof(address)) < 0 ||
        lwip_listen(s_listener, BACKLOG) < 0 ||
        lwip_getsockname(s_listener, (struct sockaddr *)&address, &size) < 0) {
        log_error("the server could not listen on port %u (%d)", (unsigned)port, errno);
        lwip_close(s_listener);
        s_listener = -1;
        return false;
    }
    s_port = ntohs(address.sin_port);
    return plat_task("httpd", SERVER_STACK, serve);
}

uint16_t hs_port(void)
{
    return s_port;
}
