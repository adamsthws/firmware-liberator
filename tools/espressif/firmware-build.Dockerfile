# What builds the firmware of this project's that is not ESPHome: the bridge
# (firmware/helper) for each family, with PlatformIO, which downloads its own toolchains,
# ESP-IDF's or LibreTiny's, into /root/.platformio (a volume: tools/repo/update_firmware.py
# esp32, bk7238).
FROM python:3.12.11-slim-bookworm
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        git cmake ninja-build ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir platformio==6.1.19
