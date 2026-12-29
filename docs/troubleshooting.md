# When it goes wrong

Every problem listed here actually happened while the tool was being built.

**First thing to try, always: start it again** - `start.cmd` on Windows, `sh
start.sh` on macOS or Linux, or `python3 -m tools.autoflash run` (the examples
below use that form, and the start scripts take the same options). It picks up
where it stopped, safely: every step checks the device before writing
anything.

**Where to look.** The screen shows a line for each stage; the full story is
in the run's log, `captures/devices/<MAC>/runs/<date>/run.log`, whose path the
tool prints. `--verbose` shows the same detail as it happens. The run's record
is in `autoflash-state.json` in the same directory, with the phase evidence
beside it, and `outcomes.jsonl` has a line for each run that worked in that
directory: how it ended, and where it stopped and why, in a word.
`events.jsonl` lists what each run did, step by step, for the test suites.

**A problem not listed here may be new.** Please open an
[issue](https://github.com/adamsthws/firmware-liberator/issues/new?template=bug-report.yml)
for it, so the fix helps everyone after you. When a run fails, the tool ends
with where to open one, [firmwareliberator.com/issues](https://firmwareliberator.com/issues),
and where its log is; its report, with its ID, is on your clipboard to paste in. The log is safe to share: it writes what identifies
you, your network or your device as `<email>`, `<wifi-name>`, `<device-id>`
and so on. To ask a question, start a
[discussion](https://github.com/adamsthws/firmware-liberator/discussions) of
your own.

---

## Your computer

**"the device did not fetch the ... instructions from this computer"**

The device could not reach your computer. The tool adds a firewall rule itself
when it can see the firewall (ufw or firewalld on Linux, Windows Defender
Firewall, the macOS firewall), so this usually means one it cannot see -
security software, or rules managed some other way - or that the addition was
declined. The message shows the command for the firewall it found. Nothing was
written; run again once the device can get through.

On Linux, blocked connections show in the kernel log:

```sh
journalctl -k | grep "SRC=192.168.99.50"
```

On Windows the tool's rule names Python itself, so Windows Security does not
ask about Python using networks. If it once asked and "Cancel" was chosen,
that left a rule blocking Python, and Windows applies blocking rules before
allowing ones. The tool turns such rules off while it runs and back on
afterwards, within the one permission question. Running the terminal as
administrator is not needed: the tool asks for administrator rights itself,
only for its firewall rule.

**"the installer was not delivered" ("Device did not connect")**, or on a
Beken or ESP8266 device **"the device fetched 0 of ... bytes: ... never
reached this computer"**

Sonoff's firmware took the update and tried to fetch the installer (on a Beken
device, the firmware itself) from your computer, but none of its connections
reached the tool. It goes offline in
eWeLink as it starts, keeps trying for up to a few minutes, then restarts and is
back in eWeLink, unchanged, about five minutes after the command. Nothing was
written: send it again once it is back, after finding what stopped it.

To see whether your computer's firewall dropped the connections on Windows,
turn on its log of them in an administrator terminal, run the tool, then turn
it off:

```
netsh advfirewall set allprofiles logging droppedconnections enable
netsh advfirewall set allprofiles logging droppedconnections disable
```

Lines with `DROP TCP` and the device's address in
`%systemroot%\system32\LogFiles\Firewall\pfirewall.log` mean the firewall, or
other software in it, turned the device away. With none, the connections never
arrived (a capture, with Wireshark say, shows none from the device's address),
so something between them is in the way. Most often the device is on a guest
network that may not reach the computer's addresses, or the router or access
point has client isolation, which keeps Wi-Fi devices from each other. Your
computer may still reach the device, so the tool finds it, while the device
cannot reach back. Put the device on the computer's network, or let that
network reach the computer, and run again.

What the tool cannot change, it says, before it starts and again if the device
cannot connect:

- **Other security software** (Norton, McAfee, Bitdefender and the like)
  often has a firewall of its own, which can block the device whatever
  Windows' firewall allows. Allow Python in there, or pause it for the
  conversion.
- **A computer managed by an organisation** can have its firewall set, by
  Group Policy, to ignore rules added on the computer itself, and may not
  allow the administrator rights the rule needs. Ask whoever manages it, or
  use another computer.
- **A network or software that inspects encrypted connections** - common at
  work or school - makes eWeLink's and GitHub's certificates untrusted. The
  tool says so; use another network, or pause that software.

**The computer's address changed mid-run**

A network cable was unplugged, say, or the computer moved from wired to Wi-Fi.
The tool works out your computer's address afresh each time and says when it
has changed. If it chooses the wrong connection, name the address yourself:

```sh
python3 -m tools.autoflash run --listen-ip 192.168.99.20
```

Stay on one connection from the rebuild onwards, ideally wired.

**Joining the device's network: "waiting for this computer to join"**

The device answers at 192.168.4.1, and the tool carries on only once the
computer has actually joined. If the computer keeps dropping off the device's
network, close any setup page the system opened by itself: on Tasmota's setup
network every page view makes the device scan for networks, which briefly
takes its own network away.

If your home network also uses 192.168.4.x addresses and the computer has a
wired connection too, the two clash; unplug the cable while joined to the
device's network.

**An earlier installer's password is not on the clipboard**

Only an installer from an earlier release has a password on its network.
Copying it needs `xclip`, `xsel` or `wl-copy` on Linux (`pbcopy` and `clip`
are built into macOS and Windows). Without one, type it: `s60-ota-bridge`.

### Records from an earlier release

**"... captures/plugs (as releases before 3.0.0 named it) and ...
captures/devices both exist"**

Releases before 3.0.0 kept each device's backup and runs in `captures/plugs/`.
A newer release renames that folder to `captures/devices/` as it starts, but
not while both exist, as after running an earlier release again. Nothing has
been changed. Move each device's folder from
`captures/plugs/` into `captures/devices/`, delete the empty
`captures/plugs/`, and run again. Where a device has a folder in both, move
its contents across by hand, and never write over a `sonoff-backup/` already
there: the first backup is the original, and cannot be made again.

**"a run of an earlier release is converting a device right now"** means just
that: let that run finish, then run again. **"could not rename ..."** means
something has a file in that folder open; close it, and run again.

## The router rule (no longer used)

The tool no longer touches your router, so skip the destination-NAT rule an
older guide may describe. [router-rules.md](router-rules.md) says why it was
dropped and keeps the old instructions.

## A device the tool does not know

The tool converts the devices [the README lists](../README.md#what-you-need).
A model of one from another region is expected to work the same way: the UK
S60TPG and the European S60TPF have both been converted. The tool checks
rather than assumes, and stops at what it does not know:

- **"... is a ..., which this tool does not convert yet"** - eWeLink, or the
  device, reports a model the tool does not know (the tool checks the device
  once more just before it sends the installer, and says the same). Nothing
  has been written; the device is still on its Sonoff firmware. The tool can
  [read it out](readouts.md) instead, to help add it.
- **"this device's memory is not laid out as this tool expects"** - the
  installer found a memory layout the tool does not know on an Espressif
  device. Nothing has been written over its Sonoff firmware: switch the
  device off and on, and it goes back to that.
- **"the device's memory is not laid out as the Tasmota this tool installs
  has it"**, on a move from Tasmota - the Tasmota on the device was installed
  with another layout. Nothing has been written, and it keeps working. Leave
  it as it is and report it rather than forcing past the check.

In each case, please open an issue from the link the tool shows. A device
from another region that converts cleanly needs nothing more: its run's report
already tells the project ([what the tool sends](what-the-tool-sends.md)).

## The device can't be found

**"Your device was not found on this network"**

The tool lists each device in your eWeLink account that it converts, with what
it found:

- **"is offline in eWeLink"** - the device is switched off, or not on
  Wi-Fi. Switch it on and wait for the app to show it online.
- **"is at ... but is offline in eWeLink"** (under *"Your device is
  on this network but cannot reach the internet"* when it is the only
  problem) - usually the router keeps the device LAN-only. The conversion is
  sent through eWeLink, so allow it internet access, wait for the app to show
  it online, then choose *Look again*. You can block it again once it is
  converted.
- **"is online in eWeLink but not seen here"** -
  your computer is on a different network from the device, such as the 5 GHz
  or guest Wi-Fi, a different router, or a VPN. The message names the network
  the device is on.

**The device's address, typed in, is not taken**

The tool checks the hardware address answering at the address you type
against those your eWeLink account gives its devices:

- **"answered from another network"** - your computer reaches the device
  through a router or a VPN, so it cannot see the device's hardware address,
  and the conversion cannot reach the device either. Join your computer to the
  device's Wi-Fi network: the same router, not one behind another.
- **"its hardware address could not be read"** - something answered there but
  is not in your computer's list of hardware addresses: check the address in
  the eWeLink app's device info. If it is right, please open an issue with the
  run's log.
- **"is another device"** - the address belongs to something else, such as
  the router.

**"another device has ... now, and this run's ... does not answer on your network"**

You carried on a run, but another device has the address its own was at: your
router gave it out again, after a power cut, say. The tool sends that other
device nothing. It looked for the run's own by its MAC address and did not find
it. Check that your device is switched on and on your Wi-Fi, then run the tool
again: it is found at whatever address it has.

A run whose device was left part way first looks for the network such a device
raises. It then stops with "this run's device does not answer on your network"
at a step that needs it there. Do the same.

If the device at that address is your device after all, it now joins your Wi-Fi
through a repeater or an access point that shows its own MAC address in place of
the device's. Let it join your router directly, as it did when the run began, or
start a new run for it with `--new` and `--device-ip`.

The tool cannot tell apart two devices behind one such repeater, as both show
its MAC address. Before you carry on a run there, check that its own device is
switched on.

**"could not tell which device the one at ... is"**

The tool acts on a device only once it knows which kind it is, as each kind
takes its own firmware. Nothing was written to it. A device on Sonoff's
firmware, given with `--device-ip`, is named by your eWeLink account, found by
its hardware address: check it is in the account you sign in to, or run the
tool without `--device-ip` and choose it from the account. A device part way
through a conversion, on firmware that does not say what it is, is named by
the record of its conversion on the computer that began it, else by the
account: run the tool on that computer, or sign in to the eWeLink account the
device was added to.

**Carrying on a conversion from another computer**

While the installer runs, the device keeps a small record of its
conversion: the kind of device, the firmware it is going to, any options
chosen, and whether a backup was taken. It holds nothing
private: no Wi-Fi details, no eWeLink account. A computer with no record of the
run reads it, checks it is this device's (its chip, flash, memory layout and
hardware address), and carries the conversion on to the same firmware without
asking. It takes its own backup first. Once Sonoff's firmware has begun to be
written over, that backup holds only what is still Sonoff's (its settings,
identity and calibration) and is kept apart, in `partial-backup-*` beside the
device's records: it cannot put Sonoff's firmware back. The full backup, if
one was taken, stays on the computer that began the conversion; from the other
computer, going back to Sonoff uses Sonoff's official firmware and the device's
identity, or eWeLink. Your Wi-Fi details are given as on any run: from your
`.env` file, or asked for.

**"No supported device in the eWeLink account ..."**

The device is in a different eWeLink account, or is one the tool does not
convert. The message lists what the account does have; choose *Use a different
eWeLink account*, or have the tool read your device out.

**"This computer could not reach eWeLink"** (or "eWeLink is unreachable")

The tool could not sign in. A device on Sonoff's firmware is found and
converted through eWeLink, so the run stops with nothing written: check your
computer's internet connection, then run it again.

**"did not answer within 180s"**

- Check it is actually powered on. This has caught everyone at least once.
- Its address may have changed. The tool finds the device by its hardware
  address on a new one by itself, asking only when it cannot be found at all.
  Your router's device list shows it under a name starting `tasmota-`.
- Your Wi-Fi may have gone, with a router restarting, say. Part way through,
  the device has no network of its own to fall back on: it keeps trying yours
  and rejoins within seconds of its return, and the tool waits.

**The device's own network**

The tool names the device's network whenever it asks you to join it. These
networks are open, and the device's page on them is at `http://192.168.4.1`.
[Device names](device-names.md) lists every name; in short:

- **Part way through a conversion** - on the installer, Safeboot, or Tasmota
  not yet set up - the device and its network go by
  `autoflash-recovery-` and the last four characters of its hardware address,
  such as `autoflash-recovery-CDEF`.
- **Once converted**, by its firmware and the last six characters:
  `tasmota-abcdef`, `esphome-abcdef` or `openbeken-abcdef`.
- **A Tasmota that started from its own defaults** names its network after
  itself, such as `tasmota-ABCDEF-1234`, or sometimes `ESP_` and six
  characters one higher, such as `ESP_ABCDF0`: the same network, and the tool
  looks for both.
- **A device an earlier release left part way, or converted,** may show that
  release's name: `Sonoff-Setup-XXXX` for its installer, mover or ESPHome, or
  `S60-OTA-Bridge-XXXX` for an older installer, with the password
  `s60-ota-bridge`. The tool looks for those too, and gives the password.

## The first install

**"Device is offline in eWeLink; refusing to send" straight after a complete
download**

That means it worked: the installer does not talk to eWeLink, so the cloud
reports the device offline, and the tool will not send the update twice. It
looks for the installer on your network, then for its
`autoflash-recovery-XXXX` network, and carries on by itself when it finds
either. If your computer's Wi-Fi is off it cannot look for that network; turn
it on and run again.

**Asked to switch the device off and on before anything is installed**

The first send did not reach the device, or it turned it down, in a way only a
restart fixes: an update cut off part way earlier still holds it, or has left
it away from eWeLink. It keeps its Sonoff firmware. Switch it off and on at
the socket, choose to send it again, and the tool waits for eWeLink to show it
online first.

**The readout firmware has not answered after it was sent (a Beken device)**

When the readout firmware Sonoff's own sent does not answer on your Wi-Fi in
a few minutes, the tool first checks whether Sonoff's firmware still answers,
on your Wi-Fi or through eWeLink:

- **"... was not installed: the device still answers on Sonoff's
  firmware"**: Sonoff's firmware refused the update or never applied it, and
  switching the device off and on would not install it. The readout stops,
  and run again it sends it again.
- **"Sonoff's firmware no longer answers either"**: the device most likely
  has the new firmware, still starting or unable to join your Wi-Fi. Switch
  it off for a few seconds at the socket, then on, and choose to look for it
  again: it starts again and tries your Wi-Fi again. If it still does not
  answer, check the Wi-Fi it was on is still there, on 2.4 GHz.
- **Asked to switch it off and on with neither said**: the tool could not
  tell (eWeLink not reached, or not signed in to in this run). Switch it off
  and on as asked.

If you quit at the question, switch the device off and on before you run the
tool again: it takes that as done, and looks for the new firmware again.

The installer a conversion sends through Sonoff's firmware is looked for
otherwise, the same on an Espressif or a Beken device: on your Wi-Fi first.
If Sonoff's firmware answers again meanwhile - it refused the installer, or
was switched off and on before the installer had done its work - the tool
sends the installer again by itself, up to three times in a run. If neither
answers, it looks for the installer's own network and asks you to join it.

The firmware the installer then writes is not checked for Sonoff's: that is
gone by then. Not answering, you are asked to switch the device off and on,
as above. On a Beken device, where the installer starts again in its place -
the device's bootloader refused what it wrote - the tool writes it again by
itself.

**"Your Wi-Fi offers WPA3 alone, which ... cannot join"**

The installer joined your Wi-Fi, or tried to, and found it offers WPA3
alone, with no WPA2 beside it. A router in transition mode, offering WPA2
and WPA3, is not this, whatever its link with the installer uses. Some
firmware the tool installs cannot join such a network
(`tools/autoflash/wifi_security.py` says which, and why), and once installed
it would never answer. The tool stops before writing any of it, with the
device on its installer. Set your router to accept WPA2 as well (often called
WPA2/WPA3, or transition mode) and run again, or choose a firmware the
message says joins it: run again from Sonoff's firmware, the tool asks which
firmware again; from another, run again with `--new`.

Where nobody has yet seen the firmware join such a network (on a Beken
device, either), the tool says so and asks whether to go on, no being the
answer if you just press Enter; a run with `--unattended` stops.

**"Your Wi-Fi requires protected management frames (PMF, or 802.11w), which ... cannot join"**

The installer found that your Wi-Fi turns away any device that does not
protect its management frames (802.11w), a setting many routers call PMF or
"management frame protection" with the choices disabled, optional (or
capable) and required. On an ESP8266 device neither the installer nor the
firmware the tool installs can join such a network: the installer says so at
once rather than trying, and the tool stops before writing any firmware. Set
your router's protected management frames to optional rather than required,
which lets devices that have them use them, and run again. Every firmware the
tool installs on an ESP32, ESP32-C3 or BK7238 device joins such a network.

**"... has no product model from eWeLink, so the tool cannot tell which Sonoff it is"**
(or, where the tool looks over your whole account, **"N device(s) have no
product model from eWeLink, so the tool cannot tell which Sonoff they are"**)

The tool checked the device, or each device, against what eWeLink says of it.
The firmware name is one that several devices share, and eWeLink gave no
product model to tell them by, so the tool cannot tell whether it is one it
converts. Nothing has been sent or written. Check the device in the eWeLink
app, or
[open an issue](https://github.com/adamsthws/firmware-liberator/issues) naming
its model.

**"Empty reply from server" when you try `curl` yourself**

Tasmota refuses commands without a `Referer` header, as a security measure,
by closing the connection, which looks exactly like the device being switched
off. Add the header, as the tool does:

```sh
curl -H "Referer: http://192.168.99.50/" "http://192.168.99.50/cm?cmnd=Status%2011"
```

**Tasmota never appears after the installer gave it your Wi-Fi**

The installer gives Tasmota the Wi-Fi details it joined with. If they stop
working (say the router restarted onto another channel and refuses the
device), Tasmota keeps retrying them and never opens its setup network.

Switch the device off and on 7 times in a row, leaving it on for only 2-3
seconds each time, then leave it on. Tasmota counts quick restarts like that,
clears its settings on the seventh, and opens its setup network as on a first
install. The tool, still waiting, carries on with the setup network.

## Uploading firmware

**The upload finishes suspiciously fast and nothing changes**

A firmware upload to an Espressif device takes tens of seconds; one that
"succeeds" in under ten wrote nothing, because Tasmota silently commits
nothing without the file's size in the request. The tool sends it; by hand,
use the device's own web page rather than a bare `curl`.

**"the device refused the upload"**

The message includes what the device said. Usually the file is wrong: check
that `sha256sum -c SHA256SUMS` passes in `artifacts/`, and that you are
uploading the file the tool named, not the `.factory.bin`.

**"The connection to the device was cut off"**

The run stopped because a transfer between your computer and the device kept
stopping part way, after the tool's own tries: "the upload to the bridge did
not complete", or "the connection to the device was lost" while it read the
backup. The device keeps what it had, so running again is safe. A strong
signal does not rule this out. Most often the cause is the link between your
router and the device, or a mesh node, Wi-Fi extender or powerline adapter
between them, which drops traffic to the device. Each firmware the tool
installs keeps its Wi-Fi awake for this
([why](technical-details.md#the-wi-fi-radio-kept-awake)).

- **If your computer has Wi-Fi** and the device is still on the installer
  (backing up, or writing the next firmware), go around the router.
  Switch the router off, or block the device on it. After about a minute the
  installer raises its own network, `autoflash-recovery-XXXX`. Join it from
  your computer, switch the router back on or unblock the device, and run the
  tool again. The installer stays on its own network while your computer is
  joined, and the tool carries on through it.
- **Otherwise**, switch the router off and on, and have the device join the
  main router rather than a mesh node, extender or powerline link.

The tool says which applies when it stops.

**"Official Tasmota was not uploaded"**

The upload failed after the tool's own tries, and you chose not to upload the
file through the device's web page. The message says why: the upload was cut
off part way, as in the entry before, or the device refused it, as in
"the device refused the upload" above.
An upload switches the device over only once it is whole, so the device keeps
the firmware it runs, and running the tool again carries on from there.

## When the device stops answering

**"The device is not answering at all"**

A device left waiting on your computer when the tool was stopped mid-stage can
answer nothing, not even its web page, though it still answers ping. Part way
through, the tool restarts a device that has stopped getting anywhere, where
its firmware has a way to; Sonoff's own firmware has none
([Espressif research](espressif-research.md#no-restart-command)). Give it two
minutes; if its web page still does not answer, switch it off and on. Wherever
this can happen, that is safe: the installer starts again whatever it was
writing, and the run carries on, sending only what is not there yet. Then
run the tool again.

**"The device is on the network but not answering yet"**

A stage stopped part way (Ctrl-C, say) keeps the device busy for up to a
minute, until it gives up. Run again straight away and the tool waits for it,
then carries on.

**"... does not answer, and this computer's last run of it left it ..."**

Nothing answers as your device, and by this computer's record its last run left
it on other firmware than Sonoff's, or part way there, so the tool does not take
it for a device on Sonoff's firmware. Leave it switched on for a few minutes and
run the tool again: a device stopped in the middle of an update answers nothing
until it gives that up. If it still does not answer, switch it off and on. To
convert another device, give its address with `--device-ip`. Asked to go back to
Sonoff's firmware, the tool stops here for any device it left on other firmware,
unless you name the one you mean with `--device-mac`.

While a device it left part way does not answer, the tool does not take another
instead, whether others answer or none does. Run unattended, it stops with this
message, for the device of its last run, and for any other it left part way that
is still on your network. One that is off your network by then is passed over
once the tool has run on another device. Otherwise you are asked which device
the run is for, the ones that do not answer among them, or one still on Sonoff's
firmware. Choose one, and the run is for that one alone, as with `--device-mac`:
the tool looks for it on your network, on the installer's own network and
through eWeLink, and does so again if you choose "Try this device again". If it
is not in the eWeLink account you signed in to, you can use another account.

A device that is on firmware you put on it by other means, or back on Sonoff's
firmware with LAN Control off where the run was not given your eWeLink account
to ask, stops an unattended run begun with `--new` in the same way each time. To
end that, run the tool yourself and, in the menu it starts with, choose "Remove
an unfinished run" for each run of that device.

**"... was not seen on Sonoff's firmware, which this computer's last run of it
was putting back"**

The last run stopped as Sonoff's firmware went back on, and the device has not
answered as it since. Switch the device off and on, check the eWeLink app shows
it online, then run the tool again.

## Slots and restarts

**A step says it was interrupted**

The tool marks a step before it starts writing, so an interruption is never
silent. Where the device shows the step finished, the tool moves on; otherwise
it does the step again, safely, as every step checks the device before it
writes and refuses if it is not as expected.

## After the rebuild

**The device is broadcasting its own Wi-Fi network**

Normally the installer writes your Wi-Fi details into Tasmota's settings,
where Safeboot and Tasmota read them. If Tasmota cannot read those settings,
it starts up asking to be configured. Join the setup network the tool
names (open, no password) and the tool sends your Wi-Fi details itself. If the
device cannot connect with them, the tool says so and leaves the device
waiting, with nothing saved; you can set the Wi-Fi up at
`http://192.168.4.1`.

If your computer cannot see Wi-Fi networks, the tool cannot spot the setup
network either: when it asks what to do about a device it cannot find, choose
*It is showing its own Wi-Fi network*.

**Safeboot is showing instead of Tasmota**

Safeboot is the small recovery firmware. Seeing it after the rebuild is normal;
after the whole run, it means the full Tasmota was never installed: run again
and let the tool redo that step.

A converted device also shows it after another firmware's whole-flash image,
such as an ESPHome `factory.bin`, was uploaded on Tasmota's *Firmware Upgrade*
page. For a file that big Tasmota switches to Safeboot, which writes it over
Tasmota, whether it then says "Upload Failed" or "Upload Successful", so the
device comes back on Safeboot every time, even switched off and on;
`SetOption78` makes no difference. Its settings are still there. Run the tool
on the computer that converted the device, or with `--device-ip` and the
device's address: it puts official Tasmota back with those settings, and goes
on to the firmware you choose, or stops there if you choose Tasmota. By hand,
upload the ordinary `tasmota32c3.bin` (`tasmota32.bin` on a classic ESP32),
not a `factory.bin`, on Safeboot's *Firmware Upgrade* page.

To move a converted device to ESPHome, choose ESPHome in the tool rather than
uploading it yourself: Tasmota's layout has a single place for firmware, and
the tool moves the device to one ESPHome can update itself in.

Safeboot has no Wi-Fi setup of its own and relies on settings already saved on
the device, which is why the installer writes Tasmota's settings, your Wi-Fi
among them, before it starts Safeboot.

## The worst case

**Power was lost while the memory layout was being rewritten**

If the device does not come back at all after that step, it cannot be
recovered over Wi-Fi. It would need opening, and a USB-serial adapter
connected to the chip inside. See
[reference/recovery-1.1.1.md](../archive/docs/reference/recovery-1.1.1.md),
written for the S60, and
[why this step cannot be undone](what-happens.md#the-step-that-cannot-be-undone).
This is the risk you accepted at the start, and the only failure that
rerunning the tool cannot fix.

## A converted device that has lost your Wi-Fi

After a new router or a changed Wi-Fi password, the device cannot join any
more.

- **ESPHome** opens its own network, such as `esphome-abcdef`, after a minute
  and a half without your Wi-Fi; join it, and its page asks for your Wi-Fi. It
  keeps trying your Wi-Fi meanwhile, so after a router restart it simply
  rejoins. It opens that network only once each time it starts: if it already
  has (your router was off for over a minute since, say), switch the device
  off and on, and it opens it a minute and a half later. (A fault of ESPHome
  2026.10, which builds the ESPHome the tool installs; ESPHome 2026.11 opens
  it every time.)
- **Tasmota** keeps trying your Wi-Fi and never opens a network by itself.
  Press its button 6 times quickly: it opens its setup network for 3 minutes
  (such as `tasmota-abcdef`, or `ESP_` and six characters). Join it, browse to
  `http://192.168.4.1` and choose your Wi-Fi.
- **OpenBeken** keeps trying your Wi-Fi and never opens a network by itself.
  Switch the device off and on five times, off again some 3 seconds after it came
  on each time, then leave it on: it takes that for a fault, starts in safe mode
  with its relay off, and opens its setup network, `openbeken-abcdef` or the name you
  gave it. Join it, browse to `http://192.168.4.1/cfg_wifi`, give it your Wi-Fi, and
  switch the device off and on (seen in the emulator, on an S61).

## A converted device that switches nothing

Tasmota answers and stays on your Wi-Fi, but has no relay or power meter: in
Home Assistant's Tasmota integration it shows only a restart button and its
Wi-Fi. Tasmota restarted six times in a row, each within 10 seconds of
starting, took that for a boot loop and went over to its fallback module,
which knows nothing of your device. A device converted by 2.1.2 or later has
its own template as that fallback and goes on switching. For one converted
earlier, [the check below](#checking-a-finished-device-at-any-time) puts the
template back and makes it the fallback, whatever the device. Or, for an S60,
in the device's web page under **Tools → Console**:

```
Backlog Template {"NAME":"Sonoff-S60","GPIO":[1,1,1,1,224,544,1,3104,1,32,1,0,0,0,0,0,0,0,1,1,1,1],"FLAG":0,"BASE":1}; Module2 0; Module 0
```

**OpenBeken** answers, but no relay, button or light works, an S61's meter reads
nothing, and the run that installed it ended with `Relay: Did not switch`: the device was
read out before it was converted, and release 3.3.0 or an earlier one of the tool did
either. The readout left settings with no pins, which OpenBeken kept. Run the tool on the
device again and choose OpenBeken: it offers its update, which sets the pins and the
meter's calibration as it starts and leaves the rest of your settings as they are.

## An ESPHome device with no page and no relay

If ESPHome is stopped within a minute of starting ten times in a row, by
switching it off and on say, it takes that for a boot loop and starts in safe
mode: on your Wi-Fi with only its update service, no page, no relay, nothing in
Home Assistant. Leave it switched on: after five minutes it restarts as
itself, with nothing lost. The tool, run meanwhile, says so and waits.

## Checking a finished device at any time

```sh
python3 -m tools.autoflash step H1 --device-ip 192.168.99.50
```

On an Espressif device on Tasmota, this repeats the check a conversion
[ends with](what-happens.md#at-the-end), comparing the bootloader, the memory
map, Safeboot and Tasmota with the known files. It also checks that Tasmota
has the device's template, as its fallback module too. It only reads, except
that a device without its template (which switches nothing) gets it back,
keeping its other settings, and one without it as the fallback gets that. It
is safe to run whenever you want reassurance.
