-- What an ESP8266 run found of the device's boot.bin, and which way it went on
-- from it (a run's report's "esp8266_boot", tools/autoflash/report_data.py
-- esp8266_boot), as columns of the report, each NULL where the report gave
-- none - a run on another chip, or one that read no boot.bin - or came from a
-- tool that sends no such field:
-- - `esp8266_boot_version`: the version boot.bin prints ('1.7(5d6f877)'), or
--   NULL where it holds none.
-- - `esp8266_boot_sha256`: its sector 0's SHA-256, its flash settings masked
--   (tools/espressif/esp8266_boot.py sector_hash), as PROBE_TESTED there
--   knows a boot.bin by. The same on every device with that boot.bin.
-- - `esp8266_boot_plan`: 'high' (the helper moved to its high link) or
--   'option-a' (left where Sonoff's updater put it); NULL before the run chose.
-- - `esp8266_boot_reason`: why (tools/autoflash/routes/esp8266/helper.py
--   REASONS): 'probed', 'fell-back', 'unlisted', 'parameter', 'layout'.
--   The nightly job emails the maintainer each boot.bin first seen the day
--   before left on option A for any reason but 'probed' (alerts.js), to try
--   next.
-- An ESP8266 run's `home_wifi_chip` (0007, written before this chip) is
-- 'esp8266'.
ALTER TABLE reports ADD COLUMN esp8266_boot_version TEXT;
ALTER TABLE reports ADD COLUMN esp8266_boot_sha256 TEXT;
ALTER TABLE reports ADD COLUMN esp8266_boot_plan TEXT;
ALTER TABLE reports ADD COLUMN esp8266_boot_reason TEXT;
