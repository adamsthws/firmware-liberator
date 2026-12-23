# ESPHome for the Sonoff Orb Socket Type E

The tool does not convert this device yet ([why](README.md#where-it-stops)),
and has no ESPHome config for it: its pins are inferred, and an ESPHome would
drive them.

## What it reports

Nothing yet: there is no config.

## Adopted into Home Assistant

Once it has a config, Home Assistant's ESPHome builder adopts a converted
device as it does the others:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

A config for it goes in `esphome.yaml` here, once its firmware or a source
gives its pins. If they are the Type F's, it is
[the Type F's config](../sonoff-ws01tpf-e/esphome.yaml) with its names changed.
