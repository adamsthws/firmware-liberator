/*
 * The SHA-256 the core checks every write and read by, by the platform's
 * choice (helper_core.h's HELPER_OWN_SHA256): mbedTLS's, or the core's own.
 */
#ifndef HELPER_SHA256_H
#define HELPER_SHA256_H

#include "helper_core.h"

#if HELPER_OWN_SHA256
#include "helper_own_sha256.h"

typedef own_sha256_ctx core_sha256_ctx;
#define core_sha256_start own_sha256_start
#define core_sha256_update own_sha256_update
#define core_sha256_finish own_sha256_finish
#else
#include "mbedtls/sha256.h"

typedef mbedtls_sha256_context core_sha256_ctx;

static inline void core_sha256_start(core_sha256_ctx *ctx)
{
    mbedtls_sha256_init(ctx);
    mbedtls_sha256_starts(ctx, 0);
}

static inline void core_sha256_update(core_sha256_ctx *ctx, const void *data, size_t length)
{
    mbedtls_sha256_update(ctx, data, length);
}

static inline void core_sha256_finish(core_sha256_ctx *ctx, unsigned char output[32])
{
    mbedtls_sha256_finish(ctx, output);
    mbedtls_sha256_free(ctx);
}
#endif

/* The SHA-256 of `length` bytes at `data`, at once. */
static inline void core_sha256(const void *data, size_t length, unsigned char output[32])
{
    core_sha256_ctx ctx;
    core_sha256_start(&ctx);
    core_sha256_update(&ctx, data, length);
    core_sha256_finish(&ctx, output);
}

#endif
