/*
 * The core's own SHA-256 (helper_own_sha256.c), apart from which the core
 * uses (helper_sha256.h): one digest at a time per context, its state
 * cleared as it finishes.
 */
#ifndef HELPER_OWN_SHA256_H
#define HELPER_OWN_SHA256_H

#include <stddef.h>
#include <stdint.h>

typedef struct {
    uint32_t state[8];
    uint64_t length;
    unsigned char block[64];
    size_t used;
} own_sha256_ctx;

void own_sha256_start(own_sha256_ctx *ctx);
void own_sha256_update(own_sha256_ctx *ctx, const void *data, size_t length);
void own_sha256_finish(own_sha256_ctx *ctx, unsigned char output[32]);

#endif
