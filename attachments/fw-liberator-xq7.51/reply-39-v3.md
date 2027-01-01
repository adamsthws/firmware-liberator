Hey @bembee

The Slampher R2 is now on the list as **Readout wanted**, and the website now accepts `Slampher_RF`, underscore and all.

If you're still happy to help, a readout from yours would be the first from a real one. Update to the latest release, then run the readout again (`start.cmd readout` on Windows): [how it works and what it sends](https://github.com/adamsthws/firmware-liberator/blob/main/docs/readouts.md).

- It copies the device's memory, then puts it back on its Sonoff firmware, with its settings and eWeLink pairing kept. I've only been able to test that in the emulator so far, not on a real Slampher R2, so please only go ahead if you can afford to lose it: if something went wrong, it might need flashing by wire.
- Keep its power on throughout, at the wall switch too.
- Your Wi-Fi details, eWeLink identity and MAC addresses are taken out before anything is sent.
- Please leave the lamp holder's button and any 433 MHz remote alone while it runs. If the button is held as the device restarts, it waits to be flashed by wire until you switch the power off and on.
- If you've set inching in eWeLink (the light switching itself off after a set time), switch the light off before you start: it may stay on past its time during the readout.

It won't convert to Tasmota or ESPHome yet. The readout is the next step towards that. What's known so far is on [its page](https://github.com/adamsthws/firmware-liberator/blob/main/devices/sonoff-slampherr2/README.md).

Two things would help too, if you know them: do you use a 433 MHz remote with it, and what does the label on the outside say for its model, version and rating? There's no need to open it.

Thanks!
