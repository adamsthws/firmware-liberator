# What builds the helper for the ESP8266 (build.sh): ESP8266_RTOS_SDK v3.4 at
# its pinned commit, with the submodules it builds from, and Espressif's
# esp-2020r3 toolchain, checked by its SHA-256.  Fetched as the image is
# built; nothing of either is in this repository.  The SDK's linker-script
# generator is patched to give the same script every run (patches/0004).
FROM ubuntu:22.04@sha256:74b12b11ffa550fba1929ad4d8d16533c34f6612728469671afba1b03b66881c
ARG SDK_COMMIT=89a3f254b63819035f65d9c5dcdae8864f1a6a8a
ARG TOOLCHAIN=xtensa-lx106-elf-gcc8_4_0-esp-2020r3-linux-amd64.tar.gz
ARG TOOLCHAIN_SHA256=0a1804b5e2231c6db8b72af6bc2a0f9a5b6994cfba29956d412651109f13fe7e
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        git make gcc libc6-dev flex bison gperf patch python3 python3-venv wget ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN git clone -q https://github.com/espressif/ESP8266_RTOS_SDK.git /sdk \
    && git -C /sdk checkout -q "$SDK_COMMIT" \
    && git -C /sdk submodule update -q --init --depth 1 components/json/cJSON components/mbedtls/mbedtls \
        components/lwip/lwip \
    && git config --system --add safe.directory /sdk
COPY patches/0004-ldgen-in-a-fixed-order.patch /tmp/
RUN patch -s -p1 -d /sdk < /tmp/0004-ldgen-in-a-fixed-order.patch && rm /tmp/0004-ldgen-in-a-fixed-order.patch
RUN wget -q -O /tmp/toolchain.tar.gz "https://dl.espressif.com/dl/$TOOLCHAIN" \
    && echo "$TOOLCHAIN_SHA256  /tmp/toolchain.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/toolchain.tar.gz -C /opt && rm /tmp/toolchain.tar.gz
RUN python3 -m venv /venv && /venv/bin/pip install -q --no-cache-dir setuptools==69.5.1 click==8.1.7 \
        pyserial==3.5 future==1.0.0 cryptography==42.0.8 pyparsing==2.3.1 pyelftools==0.31
ENV IDF_PATH=/sdk PATH=/venv/bin:/opt/xtensa-lx106-elf/bin:$PATH
