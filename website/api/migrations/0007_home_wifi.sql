-- What the helper said a run's home network asks to join (a run's report's
-- "home_wifi", tools/autoflash/report_data.py home_wifi), as columns of the
-- report, each NULL where the report gave none - a run that ran no helper -
-- or came from a tool that sends no such field:
-- - `home_wifi_security`: 'open', 'wep', 'wpa', 'wpa2', 'wpa2/wpa3',
--   'wpa3-only', or 'unknown' where the helper could not tell; never the
--   network's name.
-- - `home_wifi_chip`: the device's chip ('esp32', 'esp32c3', 'bk7238').
-- - `home_wifi_refused`: 1 where the run was refused for it, the firmware it
--   goes to (the report's `firmware`) not known to join a network offering
--   WPA3 alone (tools/autoflash/wifi_security.py JOINS_WPA3_ONLY), else 0.
--   The nightly job emails the maintainer yesterday's refusals by chip and
--   firmware (alerts.js).
ALTER TABLE reports ADD COLUMN home_wifi_security TEXT;
ALTER TABLE reports ADD COLUMN home_wifi_chip TEXT;
ALTER TABLE reports ADD COLUMN home_wifi_refused INTEGER;
