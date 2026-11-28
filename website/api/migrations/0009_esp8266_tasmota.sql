-- Which way an ESP8266 run took official Tasmota on (a run's report's
-- "esp8266_tasmota", tools/autoflash/report_data.py esp8266_tasmota), as
-- columns of the report, each NULL where the report gave none - a run on
-- another chip, or one that wrote no Tasmota - or came from a tool that sends
-- no such field:
-- - `esp8266_tasmota_route`: 'direct' (the full build written from the
--   installer's high link) or 'via-lite' (Tasmota lite written, which then
--   took the full build as its own update).
-- - `esp8266_tasmota_reason`: why (tools/autoflash/routes/esp8266/tasmota.py
--   REASONS): 'fits', 'option-a' (the installer left on option A, which the
--   report's esp8266_boot says why), 'outgrown' (the full build ends past the
--   installer's high link).
-- - `esp8266_tasmota_room`: how many bytes in front of the installer's high
--   link the full build ends, negative where it ends past it. The same on
--   every device for one release of the tool and of Tasmota.
--   The nightly job emails the maintainer each way through lite first seen
--   the day before (alerts.js): an outgrown full build first of all.
ALTER TABLE reports ADD COLUMN esp8266_tasmota_route TEXT;
ALTER TABLE reports ADD COLUMN esp8266_tasmota_reason TEXT;
ALTER TABLE reports ADD COLUMN esp8266_tasmota_room INTEGER;
