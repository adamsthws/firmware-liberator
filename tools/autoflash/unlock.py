"""A converted device's own locks - Tasmota's and OpenBeken's web password,
ESPHome's update password, web login and API key - asked for when the device
wants them, held in memory only.  Whatever refuses for want of one raises
errors.Locked, saying which (errors.LOCKS); ask() is the one place it is asked
for.
"""

from __future__ import annotations

import functools
import time
from dataclasses import dataclass
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import detect, device, errors, esphome, esphome_ota, kinds, noise, openbeken, output, prompts, runs
from tools.autoflash.device import NeedsPassword
from tools.autoflash.errors import Abort

if TYPE_CHECKING:
    from tools.autoflash.context import Context


# Found on the network, but saying whether it is a device this tool converts
# only once given its web password (Tasmota, OpenBeken) or web login (ESPHome).
LOCKED = tuple(detect.LOCKED_SECRETS)


def identify(ctx: Context, host: str) -> str | None:
    """detect.identify, with the device's web password and web login, where known."""
    return detect.identify(host, password=ctx.web_password, esphome_login=ctx.esphome_login)


def refusal(ctx: Context, running: str | None, host: str) -> errors.Locked | None:
    """detect.refusal of what identify found at `host`, given what this run was."""
    if running not in LOCKED:
        return None
    return detect.refusal(running, host, password=ctx.web_password, esphome_login=ctx.esphome_login)


def locked_out(ctx: Context, found: detect.Found) -> str:
    """Why an unattended run stops at `found`, locked: what to give."""
    return str(refusal(ctx, found.firmware, found.host))


def ask(ctx: Context, locked: errors.Locked) -> None:
    """What the device refused for want of (`locked`), asked for: the one
    place each secret is asked for, whatever refused for want of it - a
    request, a restart or a wait - so the run then does again what was
    refused.  Unattended, `locked` itself, which stops the run saying how to
    give it."""
    host = locked.host or ctx.state.input("device_ip")
    if prompts.UNATTENDED or not host:
        raise locked
    asking(locked.secret)(ctx, host)


@dataclass
class Secret:
    """A secret a device can be given: what it is called, ask() to have it
    typed (kept out of the log), and check(value): False once the device takes
    it, True if it does not, None if it did not answer - or a ValueError
    saying why it is not one at all (a key that is not base64, say)."""
    kind: str
    ask: Callable[[], Any]
    check: Callable[[Any], bool | None]


def typed_secret(prompt: str, label: str) -> Callable[[], str]:
    def ask() -> str:
        value = prompts.ask_secret(f"{prompt}: ")
        output.private(value, label)
        return value
    return ask


# A check the device gave no answer to is asked again this many times, this far
# apart, before the person is: a device busy or slow to answer one moment
# answers the next, and asking again is all they could choose.
NO_ANSWER_TRIES = 3
NO_ANSWER_PAUSE = 5.0


def answered(check: Callable[[], bool | None]) -> bool | None:
    """check(), asked again while the device gives no answer (None), up to
    NO_ANSWER_TRIES times more."""
    answer = check()
    for _ in range(NO_ANSWER_TRIES):
        if answer is not None:
            break
        output.say(f"    The device did not answer; asking it again in {NO_ANSWER_PAUSE:.0f}s.")
        time.sleep(NO_ANSWER_PAUSE)
        answer = check()
    return answer


def secret_or_retry(title: str, lines: list[str], secrets: list[Secret],
                    retry: Callable[[], bool | None], *, still: str,
                    last: str | None = None) -> tuple[Secret | None, Any]:
    """What the device takes now: one of `secrets`, typed - or, the last
    choice, none, once its owner has removed what it wanted, `retry()` saying
    as a check does whether it takes that (`still`, while it does not).
    `last`: that choice in other words.  Asked until it takes one, or the run
    is stopped.  Returns the secret and its value, or (None, None)."""
    output.transient_begin()
    prompts.section(title, lines)
    output.log_only("    What is typed is held in memory for this run only, never written to disk.")
    # Each try taken off the screen before the next, as a wrong answer to any
    # question is (prompts._retry), only why it was not taken left: tries
    # would pile up under each other.
    mark = output.mark()
    options = [f"Type its {secret.kind}" for secret in secrets]
    options.append(last or "Try again - I have removed it")
    while True:
        choice = prompts.ask_choice("What now", options)
        secret = secrets[choice] if choice < len(secrets) else None
        try:
            if secret is None:
                value, answer = None, answered(retry)
            else:
                value = secret.ask()
                answer = answered(functools.partial(secret.check, value)) if value else True
        except ValueError as exc:
            output.rewind(mark)
            prompts.warn([f"{exc}."])
            continue
        if answer is False:
            output.transient_end()
            return secret, value
        output.rewind(mark)
        prompts.warn(["The device did not answer; choose again to try once more." if answer is None
                      else f"That is not its {secret.kind}." if secret else still])


def password_or_retry(title: str, lines: list[str], check: Callable[[str | None], bool | None], *,
                      still: str, kind: str | None = None, prompt: str = "", label: str = "") -> str | None:
    """secret_or_retry for one password, its `kind` (asked as `prompt`, kept
    out of the log as `label`), or none: `check(None)` for trying again."""
    secrets = [Secret(kind, typed_secret(prompt, label), check)] if kind else []
    return secret_or_retry(title, lines, secrets, lambda: check(None), still=still)[1]


def ask_web_password(ctx: Context, host: str) -> None:
    """The web password of the Tasmota at `host`, which wants one this run
    does not have: typed, each try checked on the device, or none once it has
    been cleared on the device.  Held in memory for this run only, as the Wi-Fi
    password is."""
    wrong = bool(ctx.web_password)
    if prompts.UNATTENDED:
        raise NeedsPassword(host, wrong)
    ctx.web_password = password_or_retry("Tasmota's web password", [
        f"Tasmota on the device at {host} has a web password.",
        *(["The one given is not it."] if wrong else []),
        "Type it (user admin is filled in), or clear it - Configuration > Other >",
        "Web Admin Password, or WebPassword 0 - and try again without one.",
    ], lambda password: device.Device(host, password=password).wants_password(),
        still="Tasmota there still has a web password.",
        kind="web password", prompt="Tasmota web password", label="tasmota-password")


def openbeken_refuses(host: str, password: str | None) -> bool | None:
    """For password_or_retry: whether OpenBeken at `host` still refuses with
    `password` (none, None): None where it does not answer."""
    openbeken.use_password(host, password)
    try:
        return False if openbeken.info(host) is not None else None
    except openbeken.NeedsPassword:
        return True


def ask_openbeken_password(ctx: Context, host: str) -> None:
    """The web password of the OpenBeken at `host`, which wants one this run
    does not have: typed, each try checked on the device, or none once it has
    been turned off on the device - as Tasmota's (ask_web_password), both
    held as the device's one web password, user admin.  Held in memory for
    this run only."""
    wrong = bool(ctx.web_password)
    if prompts.UNATTENDED:
        raise openbeken.NeedsPassword(host, wrong)
    ctx.web_password = password_or_retry("OpenBeken's web password", [
        f"OpenBeken on the device at {host} has a web password.",
        *(["The one given is not it."] if wrong else []),
        "Type it (user admin is filled in), or turn it off - Config > Configure",
        "WiFi & Web, Enable web authentication - and try again without one.",
    ], lambda password: openbeken_refuses(host, password),
        still="OpenBeken there still has a web password.",
        kind="web password", prompt="OpenBeken web password", label="openbeken-password")
    openbeken.use_password(host, ctx.web_password)


ESPHOME_KEY_HINT = errors.LOCKS[errors.ESPHOME_API_KEY].hint


def esphome_key_secret(check: Callable[[bytes], bool | None]) -> Secret:
    """ESPHome's API encryption key, typed as its YAML config has it and
    `check`ed once it is one."""
    def checked(text: str) -> bool | None:
        try:
            key = noise.decode_key(text)
        except ValueError as exc:
            raise ValueError(f"That is not an API encryption key ({exc}): one is 32 bytes in base64, "
                             "as after key: under api: encryption: in the YAML config") from None
        return check(key)
    return Secret("API encryption key", typed_secret("ESPHome API encryption key", "esphome-api-key"),
                  checked)


def api_key_check(host: str, key: bytes) -> bool | None:
    """For secret_or_retry: whether ESPHome's API at `host` does not take `key`."""
    access = esphome.api_access(host, key)
    return None if access is None else access == esphome.API_KEY


def esphome_port(ctx: Context) -> int:
    """Where ESPHome's update service is on the run's device: its kind's chip
    family's port (esphome_ota.port_for) - an ESP32's 3232, an ESP8266's
    8266, LibreTiny's 8892."""
    return esphome_ota.port_for(kinds.of_run(ctx.state).family)


def esphome_update_check(host: str, password: str | None, key: bytes | None, port: int) -> bool | None:
    """For secret_or_retry: whether ESPHome's updates at `host` (on `port`)
    still want more than `password` and `key`."""
    wants = esphome_ota.wants(host, password, key, port=port)
    return None if wants is None else wants != esphome_ota.NOTHING


def ask_esphome_password(ctx: Context, host: str) -> None:
    """The update password of ESPHome at `host`, which wants one this run does
    not have: typed, each try checked on the device, or none once its owner has
    removed it - or, from an ESPHome that takes encrypted updates too, its
    API encryption key, with which it asks for no password.  Held in memory
    for this run only.  Asked on its update service's port (esphome_port)."""
    wrong = bool(ctx.esphome_password)
    if prompts.UNATTENDED:
        raise esphome_ota.NeedsPassword(wrong, host)
    port = esphome_port(ctx)
    offer = esphome_ota.probe(host, port=port)
    keyed = bool(offer and offer.encryption)
    secrets = [Secret("update password", typed_secret("ESPHome update password", "esphome-password"),
                      lambda password: esphome_update_check(host, password, None, port))]
    if keyed:
        secrets.append(esphome_key_secret(lambda key: esphome_update_check(host, None, key, port)))
    secret, value = secret_or_retry("ESPHome's update password", [
        f"ESPHome on the device at {host} has an update password.",
        *(["The one given is not it."] if wrong else []),
        "Type it, or remove 'password:' under 'ota:' in its YAML, re-flash, and",
        "try again without one.",
        *(["Its API encryption key (key: under api: encryption:) does instead."] if keyed else []),
    ], secrets, lambda: esphome_update_check(host, None, None, port),
        still="ESPHome there still has an update password.")
    if secret is not None and secret.kind == "API encryption key":
        ctx.esphome_key = noise.decode_key(value)
    else:
        ctx.esphome_password = value


def ask_esphome_key(ctx: Context, host: str, *, wifi: bool = False) -> bool:
    """The API encryption key of ESPHome at `host`, typed, each try checked
    on the device: for its updates, when it takes only encrypted ones - or none,
    once its owner has removed that - or, `wifi`, to unlock its API, which then
    gives its Wi-Fi details (they are typed otherwise).  Held in memory for
    this run only.  Returns whether it was given.  Its updates asked on
    their port (esphome_port)."""
    wrong = ctx.esphome_key is not None
    if prompts.UNATTENDED:
        if wifi:
            return False  # the Wi-Fi is asked for next, which stops the run
        raise esphome_ota.WrongKey(host) if wrong else esphome_ota.NeedsEncryption(host)
    if wifi:
        secret, value = secret_or_retry("ESPHome's API encryption key", [
            f"ESPHome on the device at {host} has an encrypted API: type its key",
            "(key: under api: encryption: in its YAML) to read its Wi-Fi details.",
        ], [esphome_key_secret(lambda key: api_key_check(host, key))],
            lambda: False, still="", last="Type the Wi-Fi details instead")
    else:
        port = esphome_port(ctx)
        secret, value = secret_or_retry("ESPHome's encrypted updates", [
            f"ESPHome on the device at {host} takes only encrypted updates.",
            *(["The key given is not it."] if wrong else []),
            "Type its API key (key: under api: encryption:), or remove encryption:",
            "under ota:, re-flash, and try again.",
        ], [esphome_key_secret(lambda key: esphome_update_check(host, ctx.esphome_password, key, port))],
            lambda: wants_key(host, ctx.esphome_password, port),
            still="ESPHome there still takes only encrypted updates.")
    ctx.esphome_key = noise.decode_key(value) if secret is not None else None
    if not wifi and secret is None and esphome_update_check(host, ctx.esphome_password, None, port) is True:
        ask_esphome_password(ctx, host)  # encryption: gone, an update password put instead
    return ctx.esphome_key is not None


def wants_key(host: str, password: str | None, port: int) -> bool | None:
    """Whether ESPHome's updates at `host` (on `port`) still want a key (they
    take only encrypted ones); None when it does not answer."""
    wants = esphome_ota.wants(host, password, None, port=port)
    return None if wants is None else wants == esphome_ota.KEY


def ask_esphome_login(ctx: Context, host: str) -> None:
    """The web login of ESPHome at `host` (web_server's auth:), which wants
    one this run does not have: typed, each try checked on the device, or none
    once its owner has removed it.  Held in memory for this run only."""
    wrong = ctx.esphome_login is not None
    if prompts.UNATTENDED:
        raise errors.Locked(errors.ESPHOME_WEB_LOGIN, host, wrong)

    def ask() -> tuple[str, str]:
        user = prompts.ask_text("ESPHome web user name")
        password = prompts.ask_secret("ESPHome web password: ")
        output.private(password, "esphome-web-password")
        return user, password

    def check(login: tuple[str, str] | None) -> bool | None:
        if login:
            esphome.use_login(host, *login)
        found = esphome.page(host)
        return None if found is None else found == "login"

    _, ctx.esphome_login = secret_or_retry("ESPHome's web login", [
        f"ESPHome on the device at {host} has a web login.",
        *(["The one given is not it."] if wrong else []),
        "Type its user name and password, or remove auth: under web_server:,",
        "re-flash, and try again without one.",
    ], [Secret("web login", ask, check)], lambda: check(None),
        still="ESPHome there still has a web login.")


def check_esphome_key(ctx: Context, host: str) -> None:
    """An API encryption key given in advance, checked on the device's API:
    asked for again, or gone on without, when it is not the device's.  One
    given for a device whose API is plain is not needed, and left unused."""
    if ctx.esphome_key is None:
        return
    access = esphome.api_access(host, ctx.esphome_key)
    if access == esphome.API_PLAIN:
        output.say("    ESPHome's API on the device is not encrypted: the API encryption key given is not needed.")
        ctx.esphome_key = None
    elif access == esphome.API_KEY:
        if prompts.UNATTENDED:
            raise esphome_ota.WrongKey(host)
        secret, value = secret_or_retry("ESPHome's API encryption key", [
            "The API encryption key given (--esphome-api-key, or AUTOFLASH_ESPHOME_API_KEY)",
            f"is not the one ESPHome on the device at {host} has: its YAML config has it, after",
            "key: under api: encryption:. Type that one; or go on without it, when the",
            "device's Wi-Fi details and its update can be had another way.",
            "A key typed is held in memory for this run only, never written to disk.",
        ], [esphome_key_secret(lambda key: api_key_check(host, key))],
            lambda: False, still="", last="Go on without it")
        ctx.esphome_key = noise.decode_key(value) if secret is not None else None


def unlock_esphome(ctx: Context) -> None:
    """What ESPHome on the device wants, known before the go-ahead - so that
    nothing is asked once the device is being changed: an API encryption key
    given, checked; then for its updates, its update password, when it has
    one (or its key, which does instead where it takes encrypted updates
    too), or its key, when it takes only encrypted updates.  Each given
    (--esphome-ota-password, --esphome-api-key, or their AUTOFLASH_ names), or
    asked for.  All on its update service's port (esphome_port)."""
    host = ctx.state.input("device_ip")
    if not host:
        return
    check_esphome_key(ctx, host)
    wants = esphome_ota.wants(host, ctx.esphome_password, ctx.esphome_key, port=esphome_port(ctx))
    if wants == esphome_ota.KEY:
        ask_esphome_key(ctx, host)
    elif wants == esphome_ota.PASSWORD:
        ask_esphome_password(ctx, host)


def unlocked(ctx: Context, found: detect.Found) -> detect.Found:
    """`found`, a device that says what it is only once given its secret
    (LOCKED), as what it is once given it."""
    locked = refusal(ctx, found.firmware, found.host)
    if locked is not None:
        ask(ctx, locked)
    if found.firmware == "openbeken-locked":
        # Its kind, and whether it is the interim firmware, as the search says them.
        on_openbeken = detect.openbeken_device(found.host, password=ctx.web_password)
        if on_openbeken is None or on_openbeken.firmware == "openbeken-locked":
            raise Abort(f"the OpenBeken at {found.host} did not answer as a device this tool converts")
        on_openbeken.mac = found.mac
        return on_openbeken
    running = identify(ctx, found.host)
    if found.firmware == "esphome-login":
        if running != "esphome":
            raise Abort(f"the ESPHome at {found.host} did not answer as a device this tool converts")
        return detect.Found(found.host, "esphome", found.mac)
    if running in ("mover", "startup", "hub"):
        running = "midway"
    if running not in ("tasmota", "midway"):
        raise Abort(f"the Tasmota at {found.host} did not answer as a device this tool converts")
    return detect.Found(found.host, running, found.mac)


def unlock_tasmota(ctx: Context) -> None:
    """The device's own Tasmota web password, when it has one, known before any
    step asks the device for anything: on a run from Tasmota, until the device
    leaves it (L2) - every firmware after that is one this tool put on.  A
    run carried on was not asked yet, nor one given the wrong password."""
    source = runs.run_source(ctx.state)
    if source == "outdated" and runs.run_firmware(ctx.state) == "tasmota":
        source = "tasmota"   # updated: an official Tasmota, its password its own
    if source not in ("tasmota", "safeboot", "untemplated") or ctx.state.is_done("L2"):
        return
    if source == "safeboot" and not ctx.state.is_done("T1"):
        return  # its safeboot first: T1 asks for it there
    host = ctx.state.input("device_ip")
    if host and ctx.device.wants_password() is True:
        ask_web_password(ctx, host)


def asking(secret: str) -> Callable[[Context, str], Any]:
    """The question for `secret` (ask), by errors.LOCKS' name for it."""
    return {
        errors.TASMOTA_WEB_PASSWORD: ask_web_password,
        errors.OPENBEKEN_WEB_PASSWORD: ask_openbeken_password,
        errors.ESPHOME_UPDATE_PASSWORD: ask_esphome_password,
        errors.ESPHOME_WEB_LOGIN: ask_esphome_login,
        errors.ESPHOME_API_KEY: ask_esphome_key,
    }[secret]
