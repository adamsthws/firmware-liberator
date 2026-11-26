/*
 * The lwIP socket calls the core's server makes (helper_http_sockets.c), for
 * the host tests: each the POSIX call lwIP names it after, with the same
 * arguments, so the server is compiled here as it is for a chip.
 */
#ifndef LWIP_SOCKETS_H
#define LWIP_SOCKETS_H

#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

#define lwip_accept accept
#define lwip_bind bind
#define lwip_close close
#define lwip_getsockname getsockname
#define lwip_listen listen
#define lwip_recv recv
#define lwip_select select
#define lwip_send(socket, data, length, flags) send((socket), (data), (length), (flags) | MSG_NOSIGNAL)
#define lwip_setsockopt setsockopt
#define lwip_socket socket

#endif
