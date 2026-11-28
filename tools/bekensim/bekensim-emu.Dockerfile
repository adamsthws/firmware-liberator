# bekensim in one container: openshwprojects' BekenEmulator, its C++ rewrite,
# unmodified upstream at the commit tools/bekensim/UPSTREAM pins, with
# tools/bekensim/patches/ applied. One image for both chips run on it: the
# ESP8266 emulator's devices and the Beken emulator's on its bekensim engine.
# Build it with image.sh (esp8266-emu.sh and beken-emu.sh run it), never by
# hand: it downloads the source archive, checks it and labels the image.
# No firmware and no ROM is in the image: the ESP8266's mask ROM is emulated
# (tools/bekensim/README.md), and a device's flash is built at run time from
# files fetched where they are published (an ESP8266's by flash.py, a Beken's
# by beken-emu.sh), then mounted in.
FROM ubuntu:24.04 AS build
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        g++ make patch xz-utils \
    && rm -rf /var/lib/apt/lists/*
# The archive's hash, as UPSTREAM pins it; image.sh passes it.
ARG SOURCE_SHA256
COPY upstream.tar.xz /tmp/
RUN echo "$SOURCE_SHA256  /tmp/upstream.tar.xz" | sha256sum -c - \
    && mkdir /src && tar -xJf /tmp/upstream.tar.xz -C /src --strip-components=1
COPY patches/ /patches/
RUN cd /src && for p in /patches/*.patch; do patch -s -p1 --fuzz=0 < "$p"; done \
    && make -j"$(nproc)" bekensim unittests >/dev/null

# python3: the device's side, standard library only, also as python, the name
# tools/repo/device-net.sh and the Beken computer (computer.sh) run it by.
# iproute2, iptables and dnsmasq are the device's home router on its Docker
# network, as the Beken emulator's are (tools/repo/device-net.sh, which both
# run). For a Beken device on bekensim (tools/beken/emulator/): openssl, with
# which its stub makes its CA and leaf (stock_cloud.py); ca-certificates, the
# system's roots its computer trusts beside the stub's CA (computer.sh); ping,
# the sweep the tool makes for the device; busybox, its udhcpc, the address a
# computer takes on the device's own network (wifi join).
FROM ubuntu:24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        python3 python-is-python3 iproute2 iptables dnsmasq openssl ca-certificates iputils-ping busybox \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /src/bekensim /src/unittests /opt/bekensim/
# AUTOFLASH_EMULATED: every run on the emulator's computer is one, however it
# was started, so none ever reaches the project's website (hostsys.emulated).
ENV PATH=/opt/bekensim:$PATH PYTHONDONTWRITEBYTECODE=1 AUTOFLASH_EMULATED=1
WORKDIR /work
