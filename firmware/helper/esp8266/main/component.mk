# The helper's layer, and the core it is built with (../../core).
COMPONENT_SRCDIRS := . ../../core
COMPONENT_ADD_INCLUDEDIRS := . ../../core

# The platform's choices (helper_core.h): a 4 KiB write, the core's own
# SHA-256, the small platform's stacks, and a Wi-Fi of its own that joins no
# network offering WPA3 alone (its supplicant is built without SAE) and none
# requiring protected management frames (pmf_cfg left zero).  The
# high link is the build's (LINK_HIGH), and its profile reads no stock
# settings (HELPER_STOCK=0).
#
# The helper must never join a network the final firmware cannot: on the
# ESP8266 every final (Tasmota and ESPHome, on the NONOS SDK through
# Arduino) joins with WPA2-PSK at most, no SAE and no protected management
# frames, and so does this helper (no SAE, pmf_cfg left zero, no WPA3 here).
# Its having joined is then the proof that the final can join again, and a
# network it cannot join never reaches the final's write. That is why a
# security the scan reads as unknown is safe on this chip: the reading only
# gives the reason. It holds only while the helper gains no ability the
# final lacks (tests/repo/test_esp8266_helper.py, WifiAbilityTests).
HELPER_STOCK ?= 1
CFLAGS += -DWRITE_LIMIT=0x1000 -DHELPER_OWN_SHA256=1 -DSERVER_STACK=4096 -DWATCH_STACK=2560 \
    -DRESTART_STACK=1536 -DHELPER_PAGE=1 -DHELPER_JOINS_WPA3=0 -DHELPER_JOINS_PMF=0 \
    -DLINK_HIGH=$(LINK_HIGH) -DHELPER_STOCK=$(HELPER_STOCK)
