/* The few mbedTLS SHA-256 calls, for the host tests: the core's own SHA-256
 * (firmware/helper/core/helper_own_sha256.c) behind mbedtls/sha256.h, so the
 * core is compiled here with mbedTLS's names, as ESP-IDF builds it. */

#include <string.h>

#include "mbedtls/sha256.h"

void mbedtls_sha256_init(mbedtls_sha256_context *ctx)
{
    memset(ctx, 0, sizeof(*ctx));
}

void mbedtls_sha256_free(mbedtls_sha256_context *ctx)
{
    memset(ctx, 0, sizeof(*ctx));
}

int mbedtls_sha256_starts(mbedtls_sha256_context *ctx, int is224)
{
    if (is224) {
        return -1; /* never asked for */
    }
    own_sha256_start(&ctx->own);
    return 0;
}

int mbedtls_sha256_update(mbedtls_sha256_context *ctx, const unsigned char *input, size_t length)
{
    own_sha256_update(&ctx->own, input, length);
    return 0;
}

int mbedtls_sha256_finish(mbedtls_sha256_context *ctx, unsigned char output[32])
{
    own_sha256_finish(&ctx->own, output);
    return 0;
}

int mbedtls_sha256(const unsigned char *input, size_t length, unsigned char output[32], int is224)
{
    mbedtls_sha256_context ctx;
    mbedtls_sha256_init(&ctx);
    int failed = mbedtls_sha256_starts(&ctx, is224);
    if (!failed) {
        mbedtls_sha256_update(&ctx, input, length);
        mbedtls_sha256_finish(&ctx, output);
    }
    mbedtls_sha256_free(&ctx);
    return failed;
}
