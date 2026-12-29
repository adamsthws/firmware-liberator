-- What the reports of 4.0.0 say that earlier ones do not: each a column of the
-- run's report (reports) or the readout's (readout_reports), NULL where the
-- report gave none or came from a tool that sends no such field.

-- What the helper said a run's home network asks to join (a run's report's
-- "home_wifi", tools/autoflash/report_data.py home_wifi), as columns of the
-- report, each NULL where the report gave none - a run that ran no helper -
-- or came from a tool that sends no such field:
-- - `home_wifi_security`: 'open', 'wep', 'wpa', 'wpa2', 'wpa2/wpa3',
--   'wpa2-pmf', 'wpa3-only', or 'unknown' where the helper could not tell;
--   never the network's name.
-- - `home_wifi_chip`: the device's chip ('esp32', 'esp32c3', 'bk7238',
--   'esp8266').
-- - `home_wifi_refused`: 1 where the run was refused for it, the firmware it
--   goes to (the report's `firmware`) not known to join a network that asks
--   it - WPA3 alone, or protected management frames required
--   (tools/autoflash/wifi_security.py JOINS) - else 0. Which it was is the
--   row's `home_wifi_security`. The nightly job emails the maintainer
--   yesterday's refusals by chip, firmware and security (alerts.js).
ALTER TABLE reports ADD COLUMN home_wifi_security TEXT;
ALTER TABLE reports ADD COLUMN home_wifi_chip TEXT;
ALTER TABLE reports ADD COLUMN home_wifi_refused INTEGER;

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
ALTER TABLE reports ADD COLUMN esp8266_boot_version TEXT;
ALTER TABLE reports ADD COLUMN esp8266_boot_sha256 TEXT;
ALTER TABLE reports ADD COLUMN esp8266_boot_plan TEXT;
ALTER TABLE reports ADD COLUMN esp8266_boot_reason TEXT;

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

-- Where this project's ESPHome was written from on an ESP8266, and how much
-- room it left there (a run's report's "esp8266_esphome",
-- tools/autoflash/report_data.py esp8266_esphome), as columns of the report,
-- each NULL where the report gave none - a run on another chip, or one that
-- checked no ESPHome - or came from a tool that sends no such field:
-- - `esp8266_esphome_route`: 'high' (written from the installer's high link)
--   or 'user2' (option A: from user2, the installer moved there first where
--   it was in user1); NULL too where the image was refused before the
--   installer was sent.
-- - `esp8266_esphome_room`: how many bytes in front of that link ESPHome
--   ends - for a refused image, in front of user2's start - negative where
--   it ends past it and the run was refused. The same on every device for
--   one release of the tool.
ALTER TABLE reports ADD COLUMN esp8266_esphome_route TEXT;
ALTER TABLE reports ADD COLUMN esp8266_esphome_room INTEGER;

-- How a Beken device a readout stopped part way had left on its reader, in
-- place of Sonoff's firmware, was put back (a readout's report's "put_back",
-- tools/autoflash/report_data.py put_back), as columns of the readout's
-- report, each NULL where the report gave none - a device not found on the
-- reader, or left there as its owner stopped the readout - or came from a
-- tool that sends no such field:
-- - `put_back_source`: where its Sonoff firmware came from
--   (tools/autoflash/readout_beken.py PUT_BACK_SOURCES): 'backup' (this
--   computer's backup of it), 'kept-file' (the offered file kept before the
--   reader went in), 'offered' (eWeLink's offer now), 'public-copy' (the last
--   resort). NULL too where it came to none.
-- - `put_back_outcome`: how it ended (PUT_BACK_OUTCOMES): 'back' (online
--   again), 'not-online' (put back, not seen online yet), 'still-on-reader',
--   'none-found' (none of its firmware anywhere), 'ewelink-not-answering'
--   (none on the computer, and eWeLink could not be asked).
--   The nightly job emails the maintainer the day before's, counted
--   (alerts.js).
ALTER TABLE readout_reports ADD COLUMN put_back_source TEXT;
ALTER TABLE readout_reports ADD COLUMN put_back_outcome TEXT;

-- Whether eWeLink offers a device turned down as its Sonoff version is before
-- those the tool reads one that it reads (a run's and a readout's report's
-- "too_old", tools/autoflash/report_data.py too_old), as a column of the
-- report: 'offered', 'not-offered' or 'not-said' (eWeLink did not say what it
-- offers); NULL for a device not turned down for its version, or from a tool
-- that sends no such field. The version is the report's `stock_version`. The
-- nightly job emails the maintainer each kind, version and answer first
-- reported the day before (alerts.js).
ALTER TABLE reports ADD COLUMN too_old TEXT;
ALTER TABLE readout_reports ADD COLUMN too_old TEXT;

-- The size map an ESP8266's flash was found laid out by, where the device was
-- turned down as that is not its kind's (a run's and a readout's report's
-- "flash_size_map", tools/autoflash/report_data.py flash_size_map), as a column
-- of the report: a number from 0 to 15, as boot.bin's header holds it
-- (tools/espressif/esp8266_boot.py SIZE_MAPS); NULL for a device not turned
-- down for it, or from a tool that sends no such field. The nightly job emails
-- the maintainer each kind and map first reported the day before (alerts.js).
ALTER TABLE reports ADD COLUMN flash_size_map INTEGER;
ALTER TABLE readout_reports ADD COLUMN flash_size_map INTEGER;

-- What an ESP8266's Sonoff firmware was found to keep its Wi-Fi and identity
-- in, where the device was turned down as that is not what its kind's does (a
-- run's and a readout's report's "settings_kept",
-- tools/autoflash/report_data.py settings_kept), as a column of the report:
-- 'stores' (the encrypted ones of 3.4.0 on) or 'record' (the clear one before,
-- docs/espressif-research.md "Sonoff's earlier record"); NULL for a device not
-- turned down for it, or from a tool that sends no such field. The nightly job
-- emails the maintainer each kind, version and form first reported the day
-- before (alerts.js).
ALTER TABLE reports ADD COLUMN settings_kept TEXT;
ALTER TABLE readout_reports ADD COLUMN settings_kept TEXT;

-- How carrying what was set in the eWeLink app - inching, a relay that
-- switches itself back after a time, and interlock, one relay on at a time -
-- to the firmware the device went to went (a run's report's "inching" and
-- "interlock", tools/autoflash/report_data.py carried), as columns of the
-- report, on any chip, each NULL for a device that had none to carry or a run
-- that did not get so far, or from a tool that sends no such field:
-- - `inching` (tools/autoflash/inching.py OUTCOMES): 'carried', 'not all
--   carried' (a relay or more left without), 'not read' (Sonoff's settings, or
--   the firmware it left, did not say) or 'not understood' (its
--   record, or one relay's setting in it, is there and is not as the tool
--   knows it, whatever was carried of the others). The last two speak for
--   interlock too, which one record holds with it. The nightly job emails the
--   maintainer the day before's of those two (alerts.js).
-- - `interlock` (tools/autoflash/interlock.py OUTCOMES): 'carried' or 'not
--   carried'.
ALTER TABLE reports ADD COLUMN inching TEXT;
ALTER TABLE reports ADD COLUMN interlock TEXT;

-- Where a run had what it carries across of Sonoff's settings - inching,
-- interlock and a motor's setup - from (a run's report's "settings_read",
-- tools/autoflash/report_data.py settings_read; sonoff_kept.py REPORTED), as a
-- column of the report, on any chip: 'device' (read off it), 'backup' (the one
-- the run had just taken), 'record' (the device's record of the run that read
-- them), 'earlier backup' (one from before, or what an earlier run on that
-- computer found of a motor, as they could no longer be read), 'none' (nor was
-- there one) or 'not understood' (read off the device, and a motor's among them
-- not understood, so older ones gone by or none). NULL for a run that carries
-- none, a move among them but one of a device with a motor mode that nothing
-- told, or that did not get so far, or from a tool that sends no such field. The
-- nightly job emails the maintainer the day before's of the last three
-- (alerts.js).
ALTER TABLE reports ADD COLUMN settings_read TEXT;

-- How the update an ESP8266 run had Tasmota fetch from the computer went (a
-- run's report's "esp8266_update", tools/autoflash/report_data.py
-- esp8266_update), as columns of the report, each NULL where the report gave
-- none - a run on another chip, or one that had Tasmota make none - or came
-- from a tool that sends no such field:
-- - `esp8266_update_step`: 'L2' (the installer, on the way back to Sonoff's
--   firmware) or 'W2' (Tasmota lite's update to the full build).
-- - `esp8266_update_refused`: how many sends of it Tasmota refused, having
--   checked what came against the MD5 it was given.
-- - `esp8266_update_never_fetched`: how many it never came for, not reaching
--   the computer; the run then stops, Tasmota as it was.
--   The nightly job emails the maintainer each of the two, by step and
--   release of the tool, first reported the day before (alerts.js).
ALTER TABLE reports ADD COLUMN esp8266_update_step TEXT;
ALTER TABLE reports ADD COLUMN esp8266_update_refused INTEGER;
ALTER TABLE reports ADD COLUMN esp8266_update_never_fetched INTEGER;
