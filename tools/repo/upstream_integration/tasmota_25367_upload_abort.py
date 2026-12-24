"""An upload to Tasmota cut part way left the next one refused ("Upload
aborted", or "Not enough space" although the image fitted).

Meanwhile the taker of Tasmota's safeboot restarts it after an upload it
refused or that was cut, before it is sent again (resend.Taker's restart). An
ESP8266's Tasmota is sent nothing through its upload page
(routes/esp8266/own_update.py)."""

PULL = 25367
WHERE = ("tools/autoflash/routes/espressif/tasmota.py",)
THEN = ("Weigh dropping the restart after a refused upload from `safeboot_taker`, only where the "
        "Tasmota sent to is one this tool installed at the pinned release: a device converted by an earlier "
        "release, or with a Tasmota of its owner's, still has the bug. The restart after a cut upload with neither "
        "firmware answering (`resend.until_taken`) serves more than this bug. Correct the last sentence of its row in "
        "`docs/upstream-contributions.md`.")
