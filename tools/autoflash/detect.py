"""What a device on the network is running, and finding the converted ones.

A device still on Sonoff's firmware is found through eWeLink, as ever; one this
tool converted is found here, by what answers: Tasmota's command interface
naming the template of a kind of device this tool converts (kinds), ESPHome's
page with the relay the ESPHome made for it names - each, behind its web
login, once given that - or OpenBeken whose driver, built in by
this tool, says what kind of device it is on.  Midway through a conversion a
Beken device can also be running the interim firmware (the OpenBeken a run to
ESPHome installs first, which its module says it is), which a run carrying on
recognises.  An Espressif device left part way by a run of an earlier release
can be running what that release passed through: the mover (an ESPHome with
no page, which says what it is at /mover from 1.2.0, and before that has only
its update service), the startup firmware (a Tasmota safeboot), or the
interim Tasmota; this release does not carry those runs on, but says so
(routes/espressif/source.py's EARLIER_PART_WAY).
"""

from __future__ import annotations

import concurrent.futures
import http.client
import ipaddress
import socket
import urllib.error
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from . import errors, esphome, esphome_ota, hostsys, kinds, openbeken, setup_network
from tools.espressif import layouts

from .device import Device, NeedsPassword

NAMES = {
    "sonoff": "Sonoff's own firmware",
    "tasmota": "Tasmota",
    "esphome": "ESPHome",
    "openbeken": "OpenBeken",
    # OpenBeken as a run to ESPHome installs it first (routes/beken/images.INTERIM):
    # never called OpenBeken, which the person did not choose.
    "interim": "the interim firmware",
    # The readout OpenBeken (readout_beken), left by a readout stopped part way.
    "readout": "the readout firmware, left by a readout stopped part way",
    "midway": "a firmware part way through a conversion",
    # An ESP8266's or a Beken device's ESPHome answering only its update service, its page not
    # up: in safe mode, which routes/source.esphome_safe_mode waits out.
    "esphome-update": "ESPHome's update service alone, its page not up",
    "untemplated": "Tasmota without the device's template",
    "outdated": "an earlier release of the firmware this tool installs",
    "installer": "this tool's installer, part way from Sonoff's firmware",
    "safeboot": "Tasmota's safeboot, its Tasmota missing",
    "locked": "Tasmota with a web password",
    "esphome-login": "ESPHome with a web login",
    "openbeken-locked": "OpenBeken with a web password",
}

# What identify says of a device that says what it is only once given a
# secret it was not given, or not the right one: the secret it wants.
LOCKED_SECRETS = {"locked": errors.TASMOTA_WEB_PASSWORD, "esphome-login": errors.ESPHOME_WEB_LOGIN,
         "openbeken-locked": errors.OPENBEKEN_WEB_PASSWORD}


# What each locked one (LOCKED_SECRETS) may be, once given its secret: a wait or a
# check telling the firmware a device runs from another takes it for any.
LOCKED_AS = {"locked": {"tasmota", "hub", "startup"}, "openbeken-locked": {"openbeken", "interim", "readout"},
             "esphome-login": {"esphome"}}


def among(running: str | None, names: Iterable[str]) -> bool:
    """Whether `running`, as identify says it, is one of `names`: a locked
    one (LOCKED_SECRETS) where what it may be (LOCKED_AS) is - an OpenBeken with a
    web password is still OpenBeken, whatever its password."""
    names = set(names)
    return running in names or bool(LOCKED_AS.get(running or "", set()) & names)


def refusal(running: str | None, host: str, *, password: str | None = None,
            esphome_login: tuple[str, str] | None = None) -> errors.Locked | None:
    """The error a wait or a restart raises at once where identify found
    `running` locked (LOCKED_SECRETS) at `host`, given `password` and `esphome_login`:
    none comes by waiting. None for anything else."""
    secret = LOCKED_SECRETS.get(running or "")
    if secret is None:
        return None
    given = esphome_login is not None if secret == errors.ESPHOME_WEB_LOGIN else bool(password)
    return errors.Locked(secret, host, given)


def _is_installer(host: str, timeout: float) -> bool:
    """This tool's installer (the bridge) answers, by its /status."""
    return setup_network.helper_answers(host, timeout)
# What the mover's GET /mover begins with (devices/mover_routes.h: its
# project's name, the classic ESP32's with -esp32 after it).
MOVER_SAYS = "liberator.mover"


def _is_mover(host: str, timeout: float) -> bool:
    """This tool's mover says so at /mover: busy or stuck, its update service
    may not answer."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://{host}/mover", timeout=timeout) as reply:
            return reply.read(256).decode("utf-8", "replace").startswith(MOVER_SAYS)
    except Exception:  # noqa: BLE001 - anything but the mover answering
        return False


SONOFF_TABLE_SHA256 = layouts.SONOFF_DUAL_OTA.table_sha256
KNOWN_STOCK_TABLES = tuple(table for layout in layouts.ALL
                           for table in (layout.table_sha256, layout.interim_sha256, layout.temporary_sha256)
                           if table)
SONOFF_LAN_PORT = 8081


@dataclass
class Found:
    host: str
    firmware: str          # sonoff, tasmota, esphome; mover, startup midway
    mac: str | None = None
    name: str | None = None
    kind: str | None = None  # its kinds.Kind's key, where what it runs says

    def describe(self) -> str:
        if self.firmware in LOCKED_SECRETS:
            # Which device it is at all, it says only once given its secret.
            lock = errors.LOCKS[LOCKED_SECRETS[self.firmware]]
            return (f"the {lock.firmware} at {self.host}, which has {errors.article(lock.what)} {lock.what} "
                    "(asked for next)")
        what = NAMES.get(self.firmware, self.firmware)
        return f"the device at {self.host}{f' ({self.name})' if self.name else ''}, running {what}"


def _port_open(host: str, port: int, timeout: float) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _tasmota(host: str, timeout: float,
             password: str | None = None) -> tuple[str, str | None, str | None] | None:
    """("tasmota", "startup" or "hub", its name, its kind's key) if a Tasmota
    of this tool's answers.

    A safeboot - Tasmota's own, or an earlier release's startup firmware,
    which look alike - answers no commands, so says
    nothing more (converted_devices takes only one with a MAC this computer
    knows).  A Tasmota on Sonoff's partition table is one part way through a
    conversion (the Berry Tasmota the routes pass through), whatever its
    template; official Tasmota on its own layout counts only with the
    template of a kind of device this tool converts, which names the kind.

    A Tasmota with a web password is given `password` - only once it has
    said it is a Tasmota that wants one, so the password goes to nothing else
    on the network - and raises NeedsPassword without it, or when it is not its own.
    """
    device = Device(host, timeout=timeout)
    if device.wants_password(timeout):
        device = Device(host, timeout=timeout, password=password)
        if not password or device.wants_password(timeout):
            raise NeedsPassword(host, bool(password))
    try:
        if device.is_safeboot():
            return "startup", None, None
        status = device.command("Status 0")
        if isinstance(status, dict) and "StatusFWR" not in status:
            status["StatusFWR"] = device.command("Status 2").get("StatusFWR", {})
    except urllib.error.HTTPError:
        return None  # it answered: no Tasmota
    except (OSError, http.client.HTTPException):
        # Its web page open, its commands not answered - in time, or at all,
        # its connection dropped: a Tasmota whose Berry is held (the routes'
        # own, by a phase whose server is gone, say) is asked again, never
        # taken for one without its template once it answers.
        raise Unreadable(host) from None
    except Exception:  # noqa: BLE001 - anything but Tasmota answering
        return None
    if not isinstance(status, dict) or "Status" not in status:
        return None
    name = status.get("StatusNET", {}).get("Hostname")
    version = str(status.get("StatusFWR", {}).get("Version", ""))
    try:
        # Or the interim layout a commit stopped part way leaves: the same
        # Tasmota, its settings moved aside, which the next step puts back.
        sonoff_layout = device.sha_region(0x8000, 0x1000, timeout=20) in KNOWN_STOCK_TABLES
    except Exception:  # noqa: BLE001 - no Berry: not one of this tool's
        if interim_build(version):
            # The routes' own, its Berry busy - with a phase whose server is
            # gone, say: not to be taken for official Tasmota on its layout.
            raise Unreadable(host) from None
        sonoff_layout = False
    # An earlier release's own Tasmota is the bluetooth build, on an ESP32 the
    # display build (interim_build).  Official Tasmota with
    # Sonoff's table is one leaving Tasmota that has not restarted yet: still
    # Tasmota, so leaving it carries on (the plan finds its writes done).
    if sonoff_layout and interim_build(version):
        return "hub", name, None
    template = _template_name(device)
    if template is None:
        # Not a Tasmota without the device's template: one too busy to say.
        raise Unreadable(host)
    kind = kinds.for_tasmota(template)
    if kind is None:
        return None  # a Tasmota, but not on a device this tool converts
    return "tasmota", name, kind.key


class Unreadable(RuntimeError):
    """A Tasmota that answered, but not what its template or layout is."""


def _template_name(device: Device) -> str | None:
    """The name of the template Tasmota runs ("" for none), or None if it would
    not say.  Asked again, then as its module, which names the template too
    ({"Module": {"0": name}}): a device just started, or answering other
    questions, can take longer than one ask allows."""
    for command in ("Template", "Template", "Module", "Module"):
        try:
            answer = device.command(command)
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(answer, dict):
            return ""
        if command == "Module":
            answer = answer.get("Module")
            return str(next(iter(answer.values()), "")) if isinstance(answer, dict) else ""
        return str(answer.get("NAME") or "")
    return None


def _esphome(host: str, timeout: float, login: tuple[str, str] | None) -> str | None:
    """"esphome" if this tool's ESPHome answers at `host` - one with the relay
    the ESPHome made for each kind of device names, or which says it is one of
    those kinds, its relay renamed by its owner; "esphome-login" for an
    ESPHome behind a web login that `login` (user name, password) is not;
    "other" for any other ESPHome; None for no ESPHome page.

    Its login goes only to a page that asked for one, and only once the
    update service there has answered as ESPHome's - Tasmota's page asks the
    same way, and the mover has no page at all - so it goes to nothing else.
    """
    found = esphome.page(host, timeout)
    if found == "login":
        if not esphome_update_service(host, timeout):
            return None
        if login is None:
            return "esphome-login"
        esphome.use_login(host, *login)
        found = esphome.page(host, timeout)
        if found == "login":
            return "esphome-login"
    if found != "esphome":
        return None
    if esphome.relay(host) is not None or kinds.for_esphome(*esphome.title(host)) is not None:
        return "esphome"
    return "other"


def openbeken_device(host: str, timeout: float = 3.0, password: str | None = None) -> Found | None:
    """An OpenBeken at `host` the tool installed on a kind of device, as it says
    (openbeken.kind): "interim" for the interim firmware, a run to ESPHome's
    part way, as it says too (openbeken.is_interim); "readout" for the
    readout firmware, on a device of no kind (openbeken.is_readout); None for
    no OpenBeken, another, or one that would not say which.

    An OpenBeken with a web password is given `password` - only once it has
    asked for one as OpenBeken, so the password goes to nothing else on the
    network - and is "openbeken-locked" without it, or when it is not its own:
    which device it is, it says only once given it."""
    try:
        found = openbeken.info(host, timeout)
    except openbeken.NeedsPassword:
        if not password:
            return Found(host, "openbeken-locked")
        openbeken.use_password(host, password)
        try:
            found = openbeken.info(host, timeout)
        except openbeken.NeedsPassword:
            return Found(host, "openbeken-locked")
    if found is None:
        return None
    name = str(found.get("shortName") or "") or None
    kind = openbeken.kind(host, found, timeout)
    if kind is None:
        if openbeken.is_readout(host, timeout):
            return Found(host, "readout", name=name)
        return None  # an OpenBeken, but not on a device this tool converts
    interim = openbeken.is_interim(host, timeout)
    if interim is None:
        return None  # asked again later, never taken for the device's own OpenBeken
    return Found(host, "interim" if interim else "openbeken", name=name, kind=kind.key)


def answers_as_tasmota(host: str, timeout: float = 3.0) -> bool:
    """Whether Tasmota answers at `host`: not an OpenBeken, which takes
    Tasmota's commands too - the tool never puts Tasmota on a Beken device."""
    try:
        status = Device(host, timeout=timeout).command("Status 0")
    except Exception:  # noqa: BLE001 - anything but Tasmota answering
        return False
    return isinstance(status, dict) and "Status" in status and not openbeken.is_openbeken(host, timeout)


def interim_build(version: str) -> bool:
    """Whether Tasmota's version says it is one of the builds a route runs part way."""
    return "bluetooth" in version or "display" in version


def tasmota(host: str, *, timeout: float = 3.0,
            password: str | None = None) -> tuple[str, str | None, str | None] | None:
    """What a Tasmota at `host` is to this tool: (what it runs, its name, its
    kind's key), as identify sees it - or None. Unreadable and NeedsPassword as there."""
    return _tasmota(host, timeout, password)


def esphome_update_service(host: str, timeout: float = 3.0) -> str | None:
    """The chip family whose port ESPHome's update service answers on at
    `host` (esphome_ota.PORTS: an ESP32's, an ESP8266's, LibreTiny's on a
    Beken device), each asked, the device's kind not known yet - or None
    where it answers on none."""
    for family, port in esphome_ota.PORTS.items():
        if esphome_ota.probe(host, port=port, timeout=timeout) is not None:
            return family
    return None


def identify(host: str, *, timeout: float = 3.0, password: str | None = None,
             esphome_login: tuple[str, str] | None = None) -> str | None:
    """sonoff, tasmota, esphome, openbeken; interim, the interim firmware
    part way to ESPHome; mover, startup or hub midway; esphome-update, an
    ESP8266's or a Beken device's ESPHome answering only its update service; locked, a
    Tasmota whose web password `password` is not; openbeken-locked, an
    OpenBeken whose web password it is not; esphome-login, an ESPHome
    whose web login `esphome_login` is not - or None if nothing known
    answers."""
    found = _esphome(host, timeout, esphome_login)
    if found:
        return None if found == "other" else found
    if _port_open(host, 80, timeout):
        if _is_mover(host, timeout):
            return "mover"
        on_openbeken = openbeken_device(host, timeout, password)
        if on_openbeken:
            return on_openbeken.firmware
        if _is_installer(host, timeout):
            return "installer"
        try:
            found = _tasmota(host, timeout, password)
        except Unreadable:
            return None  # asked again later, not taken for something else
        except NeedsPassword:
            return "locked"
        if found:
            return found[0]
    # Only ESPHome's update service: on an ESP32 the mover's, or its ESPHome
    # in safe mode; on an ESP8266 or a Beken device, which have no mover, its
    # ESPHome's - in safe mode, or still starting.
    service = esphome_update_service(host, timeout)
    if service is not None:
        return "mover" if service == "espressif" else "esphome-update"
    if _port_open(host, SONOFF_LAN_PORT, timeout):
        return "sonoff"
    return None


def _subnets_to_search(addresses: Iterable[str], lan: dict[str, int]) -> set[str]:
    """One address for each network worth sweeping, at its size (hostsys.network_of):
    not this computer's own loopback, nor a link-local address it gave itself
    for want of a network."""
    subnets: dict[str, str] = {}
    for address in addresses:
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified:
            continue
        subnets.setdefault(str(hostsys.network_of(address, lan)), address)
    return set(subnets.values())


def converted_devices(near: str, *, others: Callable[[], dict[str, int]] | None = None,
                    known_macs: set[str] = frozenset(), timeout: float = 2.0,
                    password: str | None = None,
                    esphome_login: tuple[str, str] | None = None) -> list[Found]:
    """The devices on the network running Tasmota or ESPHome, found by asking every
    device on the network of `near` (an address on it) what it is.  If none is
    there, this computer's other networks - `others`, as hostsys.lan_networks
    gives them, asked for only then - are swept too, side by side with `near`'s
    again: the device need not be on the network this computer's internet goes
    through (a laptop on Ethernet with the device on its Wi-Fi; the emulator's
    link on Windows).  A Tasmota
    safeboot counts only with one of `known_macs`: a device this computer was
    converting, left on the startup firmware - any Tasmota mid-update looks
    the same; and a mover before 1.2.0 likewise, as any ESPHome without a web
    page (one since says it is the mover).  A Tasmota whose web password `password` is not is "locked",
    an OpenBeken whose web password it is not "openbeken-locked", and an
    ESPHome whose web login `esphome_login` is not "esphome-login": whether it
    is a device this tool converts each says only once given its own."""
    seen = hostsys.sweep(near)
    found = _ask_neighbours(seen, known_macs, timeout, password, esphome_login)
    if found or others is None:
        return found
    lan = others()
    networks = _subnets_to_search([near, *lan], lan)
    if networks <= _subnets_to_search([near], lan):
        return found   # no network but near's, swept already
    seen = hostsys.sweep(sorted(networks))
    return _ask_neighbours(seen, known_macs, timeout, password, esphome_login)


def _ask_neighbours(seen: dict[str, str], known_macs: set[str], timeout: float, password: str | None,
                    esphome_login: tuple[str, str] | None) -> list[Found]:
    """Every device the sweep saw, or the neighbour table holds, asked what it
    is: the devices, sorted by address."""
    neighbours = {**seen, **hostsys.neighbour_table()}

    def ask(item: tuple[str, str]) -> Found | None:
        host, mac = item
        if not _port_open(host, 80, timeout):
            # A mover before 1.2.0 has no web server, only ESPHome's update
            # service - as has any ESPHome built without one, or in safe mode:
            # only a device this computer knows. On an ESP8266's port or a Beken
            # device's, its ESPHome (identify).
            service = esphome_update_service(host, timeout) if hostsys.normalise_mac(mac) in known_macs else None
            if service == "espressif":
                return Found(host, "midway", mac, "the mover")
            if service is not None:
                return Found(host, "esphome-update", mac)
            return None
        found = _esphome(host, timeout, esphome_login)
        if found:
            return None if found == "other" else Found(host, found, mac)
        if _is_mover(host, timeout):
            return Found(host, "midway", mac, "the mover")   # it says it is
        # The run's web password is offered to any neighbour that refuses as
        # OpenBeken or Tasmota for want of one - only to such a one - on
        # purpose: a device the owner has already converted, and given a web
        # password, is found so on their own network.
        on_openbeken = openbeken_device(host, timeout, password)
        if on_openbeken:
            on_openbeken.mac = mac
            return on_openbeken
        if _is_installer(host, timeout):
            return Found(host, "installer", mac, "the installer")
        try:
            found = _tasmota(host, timeout, password)   # as openbeken_device, above
        except Unreadable:
            # Left out this time - it is looked for again - rather than taken
            # for a Tasmota without the device's template yet, and sent the wrong way.
            return None
        except NeedsPassword:
            return Found(host, "locked", mac)
        known = hostsys.normalise_mac(mac) in known_macs
        if not found:
            # Official Tasmota put on by a run stopped before it gave it the
            # device's template, or one that lost it since: any Tasmota, so only
            # a device this computer knows.
            if known and answers_as_tasmota(host, timeout):
                return Found(host, "untemplated", mac)
            return None
        if found[0] == "startup":
            if hostsys.normalise_mac(mac) not in known_macs:
                return None
            return Found(host, "midway", mac, "a Tasmota safeboot")
        return Found(host, "tasmota" if found[0] == "tasmota" else "midway", mac, found[1], found[2])

    # Each worker asks one neighbour, at its own address: what openbeken and
    # device keep for each address (the password given, whether it was
    # refused for want of it) is never touched by two at once.
    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
        results = list(pool.map(ask, neighbours.items()))
    return sorted((found for found in results if found), key=lambda f: tuple(
        int(part) for part in f.host.split(".")))
