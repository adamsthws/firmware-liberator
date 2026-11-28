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
