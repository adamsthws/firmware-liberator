/*
 * The few mbedTLS SHA-256 calls the helper's core makes, for the host tests:
 * the same names and arguments as mbedTLS 3's, which ESP-IDF builds it with,
 * so the core is compiled here as it is for a chip: the core's own SHA-256
 * behind them (sha256.c).
 */
#ifndef MBEDTLS_SHA256_H
#define MBEDTLS_SHA256_H

#include <stddef.h>
#include <stdint.h>

#include "helper_own_sha256.h"

typedef struct {
    own_sha256_ctx own;
} mbedtls_sha256_context;

void mbedtls_sha256_init(mbedtls_sha256_context *ctx);
void mbedtls_sha256_free(mbedtls_sha256_context *ctx);
int mbedtls_sha256_starts(mbedtls_sha256_context *ctx, int is224);
int mbedtls_sha256_update(mbedtls_sha256_context *ctx, const unsigned char *input, size_t length);
int mbedtls_sha256_finish(mbedtls_sha256_context *ctx, unsigned char output[32]);
int mbedtls_sha256(const unsigned char *input, size_t length, unsigned char output[32], int is224);

#endif
