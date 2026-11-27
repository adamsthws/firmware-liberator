/*
 * The core's own HTTP server (helper_http_sockets.c), tried on this computer
 * over a loopback socket, with the lwIP calls POSIX's (lwip/sockets.h) and
 * the server's timeouts shortened (TIMEOUT_S 3, PEER_CLOSES_WITHIN_S 1,
 * HEAD_WITHIN_S 2, DRAIN_WITHIN_S 4) and on this computer's loopback alone
 * (LISTEN_ON): what the core's handlers rely on of ESP-IDF's server - a
 * query whole or none, a binary body whole, a refusal arriving whole before
 * its body is read, chunks, a broken answer seen as broken, a body cut off or
 * quiet - that the computer closes first, and that no slow or idle computer
 * holds up the next: one that sends nothing, one that trickles its headers,
 * and one that trickles or pours out a refused body.  Run by
 * tests/repo/test_helper_core.py:
 *
 *     http_tests
 *
 * Each test prints "ok NAME" or "not ok NAME: line N: what"; the exit status
 * is 0 only if every check passed.
 */

#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "helper_http_sockets.h"
#include "helper_platform.h"
#include "lwip/sockets.h"

/* ---- what the server asks of the platform, and of the core ---- */

static int s_connections;

void fake_log(char level, const char *format, ...)
{
    (void)level;
    (void)format;
}

void core_connection_opened(void)
{
    s_connections++;
}

int64_t plat_uptime_us(void)
{
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (int64_t)now.tv_sec * 1000000 + now.tv_nsec / 1000;
}

void plat_sleep_ms(uint32_t ms)
{
    struct timespec wait = {.tv_sec = ms / 1000, .tv_nsec = (long)(ms % 1000) * 1000000};
    nanosleep(&wait, NULL);
}

static void *run_task(void *run)
{
    ((void (*)(void *))run)(NULL);
    return NULL;
}

bool plat_task(const char *name, uint32_t stack, void (*run)(void *unused))
{
    (void)name;
    (void)stack;
    pthread_t thread;
    return pthread_create(&thread, NULL, run_task, (void *)run) == 0 && pthread_detach(thread) == 0;
}

/* ---- the routes tried ---- */

static int query_handler(hp_req *req)
{
    char text[16] = "", answer[40];
    const int got = hp_query(req, text, sizeof(text));
    snprintf(answer, sizeof(answer), "%d:%s", got, text);
    return hp_send(req, answer, strlen(answer));
}

static uint8_t s_body[0x11000];

/* The body read whole, then said back as its length and FNV-1a hash. */
static int echo_handler(hp_req *req)
{
    const size_t length = hp_body_length(req);
    size_t received = 0;
    while (received < length) {
        const int got = hp_recv(req, s_body + received, length - received);
        if (got <= 0) {
            hp_status(req, "408 Request Timeout");
            const char *why = got == HP_TIMEOUT ? "quiet" : "cut";
            return hp_send(req, why, strlen(why));
        }
        received += (size_t)got;
    }
    uint32_t hash = 0x811C9DC5;
    for (size_t i = 0; i < received; i++) {
        hash = (hash ^ s_body[i]) * 0x01000193;
    }
    char answer[40];
    snprintf(answer, sizeof(answer), "%zu %08x", received, hash);
    return hp_send(req, answer, strlen(answer));
}

static int refuse_handler(hp_req *req)
{
    hp_status(req, "409 Conflict");
    return hp_send(req, "no", 2);
}

static int chunks_handler(hp_req *req)
{
    hp_type(req, "application/octet-stream");
    if (hp_chunk(req, "ab\0cd", 5) != 0 || hp_chunk(req, "efg", 3) != 0) {
        return -1;
    }
    return hp_chunk(req, NULL, 0);
}

static int broken_handler(hp_req *req)
{
    hp_chunk(req, "start", 5);
    return -1;
}

static int headers_handler(hp_req *req)
{
    hp_type(req, "text/plain");
    hp_header(req, "X-One", "1");
    hp_header(req, "Cache-Control", "no-store");
    return hp_send(req, "h", 1);
}

static const hp_route ROUTES[] = {
    {"/query", false, query_handler},   {"/echo", true, echo_handler},     {"/refuse", true, refuse_handler},
    {"/chunks", false, chunks_handler}, {"/broken", false, broken_handler}, {"/headers", false, headers_handler},
};

/* ---- a computer's side ---- */

static const char *s_test;
static bool s_failed;
static int s_failures;

static void check(bool passed, const char *what, int line)
{
    if (!passed) {
        printf("not ok %s: line %d: %s\n", s_test, line, what);
        s_failed = true;
    }
}

#define CHECK(condition) check((condition), #condition, __LINE__)

static int connected(void)
{
    const int sock = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in to = {.sin_family = AF_INET, .sin_port = htons(hs_port())};
    to.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    struct timeval wait = {.tv_sec = 10};
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &wait, sizeof(wait));
    return connect(sock, (struct sockaddr *)&to, sizeof(to)) == 0 ? sock : -1;
}

static bool send_all(int sock, const void *data, size_t length)
{
    const char *at = data;
    while (length > 0) {
        const ssize_t sent = send(sock, at, length, MSG_NOSIGNAL);
        if (sent <= 0) {
            return false;
        }
        at += sent;
        length -= (size_t)sent;
    }
    return true;
}

/* An answer as it came: its head, and its body (chunks joined). */
static struct {
    char head[1024];
    uint8_t body[2048];
    size_t body_length;
    int status;
    bool whole; /* its Content-Length or its last chunk came */
} s_answer;

static uint8_t s_in[8192];
static size_t s_in_used;

/* More of what the server sent; false once it has closed. */
static bool more(int sock)
{
    const ssize_t got = s_in_used < sizeof(s_in) ? recv(sock, s_in + s_in_used, sizeof(s_in) - s_in_used, 0) : 0;
    if (got <= 0) {
        return false;
    }
    s_in_used += (size_t)got;
    return true;
}

static uint8_t *find(uint8_t *from, const char *text)
{
    const size_t length = strlen(text);
    for (uint8_t *at = from; at + length <= s_in + s_in_used; at++) {
        if (memcmp(at, text, length) == 0) {
            return at;
        }
    }
    return NULL;
}

/* The answer read, as far as it says it goes. */
static void read_answer(int sock)
{
    memset(&s_answer, 0, sizeof(s_answer));
    s_in_used = 0;
    uint8_t *end;
    while ((end = find(s_in, "\r\n\r\n")) == NULL) {
        if (!more(sock)) {
            return;
        }
    }
    const size_t head = (size_t)(end - s_in);
    memcpy(s_answer.head, s_in, head < sizeof(s_answer.head) - 1 ? head : sizeof(s_answer.head) - 1);
    sscanf(s_answer.head, "HTTP/1.1 %d", &s_answer.status);
    uint8_t *body = end + 4;
    const char *length = strstr(s_answer.head, "Content-Length: ");
    if (length != NULL) {
        const size_t want = strtoul(length + 16, NULL, 10);
        while ((size_t)(s_in + s_in_used - body) < want) {
            if (!more(sock)) {
                return;
            }
        }
        memcpy(s_answer.body, body, want);
        s_answer.body_length = want;
        s_answer.whole = true;
        return;
    }
    for (;;) {
        uint8_t *line;
        while ((line = find(body, "\r\n")) == NULL) {
            if (!more(sock)) {
                return;
            }
        }
        const size_t size = strtoul((const char *)body, NULL, 16);
        while ((size_t)(s_in + s_in_used - (line + 2)) < size + 2) {
            if (!more(sock)) {
                return;
            }
        }
        if (size == 0) {
            s_answer.whole = true;
            return;
        }
        memcpy(s_answer.body + s_answer.body_length, line + 2, size);
        s_answer.body_length += size;
        body = line + 2 + size + 2;
    }
}

/* `request` sent whole, the answer read, the connection closed. */
static void ask(const char *request, const void *body, size_t length)
{
    const int sock = connected();
    send_all(sock, request, strlen(request));
    send_all(sock, body, length);
    read_answer(sock);
    close(sock);
}

static bool said(const char *text)
{
    return s_answer.body_length == strlen(text) && memcmp(s_answer.body, text, s_answer.body_length) == 0;
}

/* ---- the tests ---- */

static void test_a_query_is_given_whole_or_not_at_all(void)
{
    ask("GET /query?at=0x10&len=4 HTTP/1.1\r\nHost: x\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 200 && said("0:at=0x10&len=4"));
    /* Too long for the room given: said cut short, never taken for none. */
    ask("GET /query?at=0x100000&len=0x2000 HTTP/1.1\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 200 && strncmp((const char *)s_answer.body, "-2:", 3) == 0);
    ask("GET /query HTTP/1.1\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 200 && said("-1:"));
}

static void test_a_binary_body_comes_whole(void)
{
    static uint8_t body[0x10000];
    uint32_t hash = 0x811C9DC5;
    for (size_t i = 0; i < sizeof(body); i++) {
        body[i] = (uint8_t)(i % 7 == 0 ? 0 : i * 31);
        hash = (hash ^ body[i]) * 0x01000193;
    }
    char request[100], expected[40];
    snprintf(request, sizeof(request), "POST /echo HTTP/1.1\r\ncontent-length: %zu\r\n\r\n", sizeof(body));
    snprintf(expected, sizeof(expected), "%zu %08x", sizeof(body), hash);
    ask(request, body, sizeof(body));
    CHECK(s_answer.status == 200 && said(expected));
}

/* A refused body as long as the most it drops (DRAIN_MOST: a whole write,
 * the platform's WRITE_LIMIT) is read to its end, so the refusal arrives
 * whole. */
static void test_a_refusal_before_the_body_arrives_whole(void)
{
    static uint8_t body[WRITE_LIMIT];
    memset(body, 0x5A, sizeof(body));
    char request[100];
    snprintf(request, sizeof(request), "POST /refuse HTTP/1.1\r\nContent-Length: %zu\r\n\r\n", sizeof(body));
    ask(request, body, sizeof(body));
    CHECK(s_answer.status == 409 && s_answer.whole && said("no"));
    /* Its body still coming after the server would have stopped waiting for
     * the computer's close: read to its end all the same. */
    const int sock = connected();
    send_all(sock, request, strlen(request));
    send_all(sock, body, sizeof(body) / 2);
    plat_sleep_ms(2000);
    bool sent = true;
    const size_t step = sizeof(body) / 16;
    for (size_t at = sizeof(body) / 2; at < sizeof(body) && sent; at += step) {
        sent = send_all(sock, body + at, step);
        plat_sleep_ms(50);
    }
    read_answer(sock);
    close(sock);
    CHECK(sent && s_answer.status == 409 && s_answer.whole && said("no"));
    /* The server is ready for the next. */
    ask("GET /query?a HTTP/1.1\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 200 && said("0:a"));
}

static void test_what_no_route_takes_is_refused_as_httpd_refuses_it(void)
{
    ask("GET /nowhere HTTP/1.1\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 404 && s_answer.whole);
    ask("POST /query HTTP/1.1\r\nContent-Length: 3\r\n\r\n", "abc", 3);
    CHECK(s_answer.status == 405 && s_answer.whole);
    ask("PUT /echo HTTP/1.1\r\nContent-Length: 0\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 405);
    ask("POST /echo HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n0\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 501);
    ask("POST /echo HTTP/1.1\r\nContent-Length: 12x\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 400);
    ask("NONSENSE\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 400);
    static char long_head[3000];
    memset(long_head, 'a', sizeof(long_head) - 1);
    memcpy(long_head, "GET /query HTTP/1.1\r\nX: ", 24);
    ask(long_head, "\r\n\r\n", 4);
    CHECK(s_answer.status == 431);
}

static void test_an_answer_in_chunks_says_where_it_ends(void)
{
    ask("GET /chunks HTTP/1.1\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 200 && s_answer.whole && s_answer.body_length == 8 &&
          memcmp(s_answer.body, "ab\0cdefg", 8) == 0);
    CHECK(strstr(s_answer.head, "Transfer-Encoding: chunked") != NULL &&
          strstr(s_answer.head, "Content-Type: application/octet-stream") != NULL);
}

static void test_an_answer_broken_off_is_seen_broken(void)
{
    ask("GET /broken HTTP/1.1\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 200 && !s_answer.whole && said("start"));
}

static void test_an_answer_carries_its_headers(void)
{
    ask("GET /headers HTTP/1.1\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 200 && said("h"));
    /* In httpd's order: its own, then those the handler set, then ours. */
    CHECK(strncmp(s_answer.head, "HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 1\r\nX-One: 1\r\n"
                  "Cache-Control: no-store\r\nConnection: close", 114) == 0);
    CHECK(strstr(s_answer.head, "Content-Type: text/plain\r\n") != NULL &&
          strstr(s_answer.head, "X-One: 1\r\n") != NULL && strstr(s_answer.head, "Cache-Control: no-store\r\n") != NULL &&
          strstr(s_answer.head, "Content-Length: 1\r\n") != NULL && strstr(s_answer.head, "Connection: close") != NULL);
}

static void test_a_body_cut_off_or_quiet_is_said_so(void)
{
    int sock = connected();
    const char *request = "POST /echo HTTP/1.1\r\nContent-Length: 1000\r\n\r\n0123456789";
    send_all(sock, request, strlen(request));
    shutdown(sock, SHUT_WR);
    read_answer(sock);
    close(sock);
    CHECK(s_answer.status == 408 && said("cut"));
    sock = connected();
    request = "POST /echo HTTP/1.1\r\nContent-Length: 1000\r\n\r\n";
    send_all(sock, request, strlen(request));
    read_answer(sock);
    close(sock);
    CHECK(s_answer.status == 408 && said("quiet"));
}

/* Seconds since `began` (plat_uptime_us). */
static double since(int64_t began)
{
    return (double)(plat_uptime_us() - began) / 1e6;
}

/* A body's receives wait TIMEOUT_S, however long the request's headers
 * took within HEAD_WITHIN_S: a body coming later than what was left of the
 * headers' deadline, but within TIMEOUT_S, is read whole; one that never
 * comes is given up only after TIMEOUT_S. */
static void test_a_body_waits_its_own_timeout_not_what_the_headers_left(void)
{
    int sock = connected();
    const char *request = "POST /echo HTTP/1.1\r\nContent-Length: 2\r\n\r\n";
    send_all(sock, request, strlen(request));
    plat_sleep_ms((HEAD_WITHIN_S * 1000 + TIMEOUT_S * 1000) / 2);
    send_all(sock, "ab", 2);
    read_answer(sock);
    close(sock);
    CHECK(s_answer.status == 200 && said("2 4d2505ca"));
    sock = connected();
    request = "POST /echo HTTP/1.1\r\nContent-Length: 2\r\n\r\n";
    const int64_t began = plat_uptime_us();
    send_all(sock, request, strlen(request));
    read_answer(sock);
    const double took = since(began);
    close(sock);
    CHECK(s_answer.status == 408 && said("quiet"));
    CHECK(took > TIMEOUT_S - 0.5 && took < TIMEOUT_S + 1.5);
}

static void test_the_computer_closes_first(void)
{
    const int sock = connected();
    const char *request = "GET /query?x HTTP/1.1\r\n\r\n";
    send_all(sock, request, strlen(request));
    read_answer(sock);
    CHECK(s_answer.status == 200 && s_answer.whole);
    struct timeval wait = {.tv_usec = 300000};
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &wait, sizeof(wait));
    uint8_t byte;
    CHECK(recv(sock, &byte, 1, 0) < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)); /* still open */
    wait.tv_sec = 5;
    wait.tv_usec = 0;
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &wait, sizeof(wait));
    CHECK(recv(sock, &byte, 1, 0) == 0); /* and closed once it waited long enough */
    close(sock);
}

static void test_each_connection_is_counted(void)
{
    const int before = s_connections;
    ask("GET /query HTTP/1.1\r\n\r\n", NULL, 0);
    ask("GET /query HTTP/1.1\r\n\r\n", NULL, 0);
    CHECK(s_connections == before + 2);
}

/* The server answers another while a connection sends nothing at all, and
 * closes that one once it has been idle for HEAD_WITHIN_S. */
static void test_an_idle_connection_holds_up_no_other(void)
{
    const int idle = connected();
    CHECK(idle >= 0);
    plat_sleep_ms(200);
    const int64_t began = plat_uptime_us();
    ask("GET /query?next HTTP/1.1\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 200 && said("0:next"));
    CHECK(since(began) < 1.0);
    struct timeval wait = {.tv_sec = 5};
    setsockopt(idle, SOL_SOCKET, SO_RCVTIMEO, &wait, sizeof(wait));
    uint8_t byte;
    CHECK(recv(idle, &byte, 1, 0) == 0); /* closed by the server, unanswered */
    CHECK(since(began) < HEAD_WITHIN_S + 1.5);
    close(idle);
    /* More idle at once than it holds: the newest still answered. */
    int many[6];
    for (size_t i = 0; i < sizeof(many) / sizeof(many[0]); i++) {
        many[i] = connected();
    }
    ask("GET /query?last HTTP/1.1\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 200 && said("0:last"));
    for (size_t i = 0; i < sizeof(many) / sizeof(many[0]); i++) {
        close(many[i]);
    }
}

/* Headers trickled a byte at a time, never ending, are answered 408 within
 * HEAD_WITHIN_S of their first byte, not held for as long as they come. */
static void test_a_trickled_header_is_cut_off_in_time(void)
{
    const int sock = connected();
    const int64_t began = plat_uptime_us();
    bool closed = false;
    for (int i = 0; i < 40 && !closed; i++) {
        closed = !send_all(sock, "X", 1);
        plat_sleep_ms(150);
        struct timeval none = {.tv_usec = 1};
        setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &none, sizeof(none));
        uint8_t peek;
        closed = closed || recv(sock, &peek, 1, MSG_PEEK) > 0;
    }
    const double took = since(began);
    struct timeval wait = {.tv_sec = 5};
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &wait, sizeof(wait));
    read_answer(sock);
    close(sock);
    CHECK(closed && s_answer.status == 408 && s_answer.whole);
    CHECK(took > HEAD_WITHIN_S - 0.5 && took < HEAD_WITHIN_S + 1.5);
    ask("GET /query?after HTTP/1.1\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 200 && said("0:after"));
}

/* Whether the server has closed `sock`: a byte sent fails, or it reads its
 * end. */
static bool server_closed(int sock)
{
    struct timeval none = {.tv_usec = 1};
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &none, sizeof(none));
    uint8_t byte;
    const ssize_t got = recv(sock, &byte, 1, 0);
    return got == 0 || (got < 0 && errno != EAGAIN && errno != EWOULDBLOCK);
}

/* A refused body trickled, its Content-Length far off: the refusal comes
 * whole at once, and the connection closes within DRAIN_WITHIN_S, the body
 * still coming. */
static void test_a_trickled_refused_body_is_dropped_in_time(void)
{
    const int sock = connected();
    const char *request = "POST /refuse HTTP/1.1\r\nContent-Length: 1000000\r\n\r\n";
    send_all(sock, request, strlen(request));
    read_answer(sock);
    CHECK(s_answer.status == 409 && s_answer.whole && said("no"));
    const int64_t began = plat_uptime_us();
    char some[100];
    memset(some, 'b', sizeof(some));
    bool closed = false;
    while (!closed && since(began) < DRAIN_WITHIN_S + 3) {
        closed = !send_all(sock, some, sizeof(some)) || server_closed(sock);
        plat_sleep_ms(100);
    }
    close(sock);
    CHECK(closed && since(began) < DRAIN_WITHIN_S + 1.5);
    ask("GET /query?free HTTP/1.1\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 200 && said("0:free"));
}

/* A refused body poured out past a whole write: no more of it is read than
 * DRAIN_MOST, the connection closed at once, not once its deadline passes. */
static void test_a_refused_body_past_a_write_is_not_read_on(void)
{
    static uint8_t body[0x30000];
    memset(body, 0x5A, sizeof(body));
    const int sock = connected();
    const char *request = "POST /refuse HTTP/1.1\r\nContent-Length: 1000000\r\n\r\n";
    send_all(sock, request, strlen(request));
    read_answer(sock);
    CHECK(s_answer.status == 409 && s_answer.whole && said("no"));
    const int64_t began = plat_uptime_us();
    struct timeval wait = {.tv_sec = 2};
    setsockopt(sock, SOL_SOCKET, SO_SNDTIMEO, &wait, sizeof(wait));
    send_all(sock, body, sizeof(body)); /* fails part way once it closes */
    bool closed = false;
    while (!closed && since(began) < DRAIN_WITHIN_S + 2) {
        closed = server_closed(sock);
        plat_sleep_ms(50);
    }
    close(sock);
    CHECK(closed && since(began) < DRAIN_WITHIN_S - 1.5);
    ask("GET /query?free HTTP/1.1\r\n\r\n", NULL, 0);
    CHECK(s_answer.status == 200 && said("0:free"));
}

static const struct {
    const char *name;
    void (*run)(void);
} TESTS[] = {
#define TEST(name) {#name, name}
    TEST(test_a_query_is_given_whole_or_not_at_all),
    TEST(test_a_binary_body_comes_whole),
    TEST(test_a_refusal_before_the_body_arrives_whole),
    TEST(test_what_no_route_takes_is_refused_as_httpd_refuses_it),
    TEST(test_an_answer_in_chunks_says_where_it_ends),
    TEST(test_an_answer_broken_off_is_seen_broken),
    TEST(test_an_answer_carries_its_headers),
    TEST(test_a_body_cut_off_or_quiet_is_said_so),
    TEST(test_a_body_waits_its_own_timeout_not_what_the_headers_left),
    TEST(test_the_computer_closes_first),
    TEST(test_each_connection_is_counted),
    TEST(test_an_idle_connection_holds_up_no_other),
    TEST(test_a_trickled_header_is_cut_off_in_time),
    TEST(test_a_trickled_refused_body_is_dropped_in_time),
    TEST(test_a_refused_body_past_a_write_is_not_read_on),
#undef TEST
};

int main(void)
{
    if (!hs_start(ROUTES, sizeof(ROUTES) / sizeof(ROUTES[0]), 0)) {
        printf("not ok the server did not start\n");
        return 1;
    }
    for (size_t i = 0; i < sizeof(TESTS) / sizeof(TESTS[0]); i++) {
        s_test = TESTS[i].name;
        s_failed = false;
        TESTS[i].run();
        if (s_failed) {
            s_failures++;
        } else {
            printf("ok %s\n", s_test);
        }
    }
    printf("%zu tests, %d failed\n", sizeof(TESTS) / sizeof(TESTS[0]), s_failures);
    return s_failures == 0 ? 0 : 1;
}
