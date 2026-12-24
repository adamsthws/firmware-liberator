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
