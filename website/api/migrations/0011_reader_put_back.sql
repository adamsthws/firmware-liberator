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
