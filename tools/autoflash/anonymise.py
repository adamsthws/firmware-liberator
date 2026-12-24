"""What every chip family's scrub shares, and the search every readout runs
on what it would send before it sends anything.

Each family's scrub (tools/espressif/scrub.py for an ESP32, tools/espressif/
esp8266_scrub.py for an ESP8266, tools/beken/scrub.py for a Beken device)
knows where its firmware keeps the owner's things. It takes each out of its
own field, whatever its length (star_field), notes it in a Taken - with what
replaces it, a made-up value of its shape (made_up) or stars - and then
replace_taken replaces every other copy of it throughout the flash, in every
form it may be kept in (text_forms, mac_forms), and every Wi-Fi key made
from a password it took (pmks). A made-up value keeps the first character
of the value it replaces, where that is ASCII (made_up), so a device id still reads as the kind
it is (10000...): one character, the same for every device of a kind, is
all it gives away. Nothing in the firmware's own code (Taken.kept)
is changed: a value found there is the firmware's.

The rule for a short value is the same in every family: taken out of its own
field always, but looked for anywhere else only at MIN_LEN or more, and not
one byte over and over (sweeps), as such a value turns up by chance in bytes
that are not it, which would be spoilt. Within a longer base64 text
(base64_within) the shortest is longer: what a value alone decides there
must be MIN_BASE64_WITHIN characters, so one of 4 or 5 bytes has no form
within such a text, and one of 6 only where it starts a group of three
bytes. By design: a shorter part turns up by chance in any base64 text.
Each is still looked for as its own base64.

Then check searches every file a readout would send for every value taken
out, in all those forms, outside the firmware's code; with the family's own
searches (Taken.checks, Taken.file_checks) besides. Anything found raises Missed, and the
readout is not sent (tools/autoflash/readout.py).
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import AnyStr, Callable, Iterable, Mapping

# The shortest value looked for across the whole flash (sweeps): a shorter
# one turns up by chance in bytes that are not it.
MIN_LEN = 4
# The fewest different bytes in a MAC looked for (Taken.mac).
MAC_VALUES = 3
# The file of a readout that holds the device's flash: the only one with
# firmware code in it (Taken.kept).
FLASH = "flash.bin"
# The made-up MAC a copy holds in place of the device's, in every file of it
# (tools/repo/leak-scan-allow's example).
MADE_UP_MAC = "12:34:56:ab:cd:ef"


class Missed(ValueError):
    """Something of the device's or its owner's is left in the copy: it is
    never sent. Says what, never the value."""


def made_up(value: AnyStr) -> AnyStr:
    """A value in the form of `value`, as many bytes long, naming nobody: each
    letter, digit and byte outside ASCII (a character there is two to four 0s)
    a 0, but an ASCII first character, kept, so a device id still starts 1000.
    One with no ASCII letter or digit, a name in Chinese say, has no form to
    keep: every character of it is made 0s."""
    data = value.encode() if isinstance(value, str) else value
    if re.search(rb"[0-9A-Za-z]", data):
        made = (data[:1] if data[:1].isascii() else b"0") + re.sub(rb"[0-9A-Za-z\x80-\xff]", b"0", data[1:])
    else:
        made = re.sub(rb"[^\0-\x1f]", b"0", data)
    return made.decode() if isinstance(value, str) else made


def sweeps(value: bytes) -> bool:
    """Whether `value`, taken out of its own field, is replaced and looked for
    everywhere else too: MIN_LEN bytes or more, and not one byte over and
    over (filler, erased flash), which turns up by chance in bytes that are
    not it."""
    return len(value) >= MIN_LEN and len(set(value)) > 1


def replace_all(out: bytearray, old: bytes, new: bytes, kept: Iterable[range]) -> int:
    """Every copy of `old` in `out` made `new`, of its length, but those
    starting in `kept` (the firmware's own code); how many were."""
    if len(new) != len(old):
        raise ValueError("a value is replaced only by one of its own length, so nothing else moves")
    kept = list(kept)
    count, at = 0, out.find(old)
    while at >= 0 and old:
        if not any(at in area for area in kept):
            out[at : at + len(old)] = new
            count += 1
        at = out.find(old, at + len(old))
    return count


def star_field(out: bytearray, at: int, size: int, length: int | None = None) -> bytes:
    """The text in the field of `size` bytes at `at` - its first `length`
    bytes where that is given and fits, else up to its first 0 - starred in
    `out` whatever its length, and returned; and what the field still held past
    it made 0s, a longer text an earlier one left the end of, say. A field
    cleared by its first byte alone holds all but that of what it held: that is
    returned, and the whole field made 0s. b"" where the field holds nothing
    (0s, or erased flash, 0xFF, as a field never given a value holds)."""
    found = bytes(out[at : at + size])
    text = found[:length] if length and length <= size else found.split(b"\0", 1)[0]
    if not text.strip(b"\0\xff"):
        left = max(re.findall(rb"[^\0\xff]+", found), key=len, default=b"")
        if left:
            out[at : at + size] = bytes(size)
        return left
    out[at : at + len(text)] = b"*" * len(text)
    if found[len(text):].strip(b"\0\xff"):
        out[at + len(text) : at + size] = bytes(size - len(text))
    return text


def escaped(value: bytes) -> bytes:
    """`value` as a JSON string holds it, without its quotes."""
    return json.dumps(value.decode("utf-8", "replace"))[1:-1].encode()


# The shortest part of a longer base64 text that a value alone decides, for
# it to be looked for there (base64_within): 8 characters, 48 bits, never
# found by chance; a value too short for that at an alignment is looked for
# there only as its own base64 (text_forms).
MIN_BASE64_WITHIN = 8


def base64_within(value: bytes) -> list[bytes]:
    """`value` as it is within a longer base64 text - a record kept as text,
    say, its prefix lost - at each of the three places it can start in a
    group of three bytes, in either alphabet (standard, then URL-safe): the
    characters it alone decides, those holding bits of the bytes either side
    of it left out. The same order and lengths for any value of a length,
    so one's replace another's one for one; at an alignment whose part is
    shorter than MIN_BASE64_WITHIN, none."""
    forms = []
    for encode in (base64.b64encode, base64.urlsafe_b64encode):
        for align in range(3):
            first = -(-8 * align // 6)                   # the first character all of whose bits are the value's
            last = 8 * (align + len(value)) // 6         # past the last one
            text = encode(bytes(align) + value + bytes(2))[first:last]
            if len(text) >= MIN_BASE64_WITHIN:
                forms.append(text)
    return forms


def text_forms(value: bytes) -> list[bytes]:
    """Every form a text value is kept in: as it is, JSON-escaped, hex in
    either case, base64, and within a longer base64 text (base64_within).
    The same order for any value of a length, so one's forms replace
    another's one for one."""
    return [value, escaped(value), value.hex().encode(), value.hex().upper().encode(), base64.b64encode(value),
            *base64_within(value)]


def mac_bytes(text: str) -> bytes | None:
    """A MAC written as text (12:34:56:AB:CD:EF, 12-34-..., 123456abcdef)."""
    digits = re.sub(r"[:-]", "", text)
    return bytes.fromhex(digits) if re.fullmatch(r"[0-9A-Fa-f]{12}", digits) else None


def mac_forms(mac: bytes) -> list[bytes]:
    """Every form a MAC is kept in: its bytes either way round, and as text
    in either case with ":", "-" or nothing between, its last three bytes
    alone (an ESP8266's soft access point's name, its chip id), and its
    SHA-256 as a run's record keeps it. The same order for any MAC, so one's
    forms replace another's one for one."""
    forms = [mac, mac[::-1]]
    for case in (str.lower, str.upper):
        pairs = [case(f"{byte:02x}") for byte in mac]
        forms += [sep.join(pairs).encode() for sep in (":", "-", "")] + ["".join(pairs[3:]).encode()]
    # As a run's record keeps it (run_record.mac_sha256).
    return forms + [hashlib.sha256(":".join(f"{byte:02x}" for byte in mac).encode()).hexdigest().encode()]


def pmk(password: bytes, name: bytes) -> bytes:
    """The key a station keeps to join network `name` with `password` faster."""
    return hashlib.pbkdf2_hmac("sha1", password, name, 4096, 32)


def pmk_forms(key: bytes) -> list[bytes]:
    """A PMK as bytes, and as hex in either case."""
    return [key, key.hex().encode(), key.hex().upper().encode()]


@dataclass
class Taken:
    """What a family's scrub took out, for the replacement and the search
    after it: each value's bytes and what replaces them, by what it is
    (never shown); the MACs; what was taken out whole, as it was; and where
    the firmware's own code is in the flash, never changed or searched."""
    # What it holds is the owner's: never in its repr, so never in a
    # traceback or a log line that prints one.
    values: dict[bytes, tuple[bytes, str]] = field(default_factory=dict, repr=False)
    macs: dict[bytes, bytes] = field(default_factory=dict, repr=False)
    # Every Wi-Fi network's name and password taken out, however short, for
    # their PMKs (pmks): 32 bytes, never found by chance.
    names: set[bytes] = field(default_factory=set, repr=False)
    passwords: set[bytes] = field(default_factory=set, repr=False)
    # Taken out whole (an ESP8266 store's record as it was), by what it is.
    whole: dict[bytes, str] = field(default_factory=dict, repr=False)
    kept: list[range] = field(default_factory=list)
    # The family's own searches of the flash, each naming what it finds.
    checks: list[Callable[[bytes], Iterable[str]]] = field(default_factory=list)
    # Its own search of another file of the readout, by the file's name.
    file_checks: dict[str, Callable[[bytes], Iterable[str]]] = field(default_factory=dict)

    def value(self, old: str | bytes, new: str | bytes, what: str) -> None:
        """`old`, to be replaced by `new` wherever else it is: only one that
        sweeps (its own field takes it out whatever it is)."""
        old, new = (text.encode() if isinstance(text, str) else text for text in (old, new))
        if sweeps(old) and old != new:
            self.values[old] = (new, what)

    def wifi(self, name: bytes = b"", password: bytes = b"") -> None:
        """A network's name or password taken out of its field, to be starred
        wherever else it is, and its PMK."""
        if name:
            self.names.add(name)
            self.value(name, b"*" * len(name), "a Wi-Fi network's name")
        if password:
            self.passwords.add(password)
            self.value(password, b"*" * len(password), "a Wi-Fi password")

    def mac(self, old: bytes, new: bytes) -> None:
        """A MAC, and the one its locally administered form makes, to be
        replaced by `new` in every form. Not one of fewer than MAC_VALUES
        different bytes: no device's address is, and six bytes of a record not
        filled in, all but one of them 0, are all over a flash."""
        if len(old) == 6 and old != new and len(set(old)) >= MAC_VALUES:
            self.macs[old] = new
            self.macs.setdefault(bytes([old[0] | 2]) + old[1:], bytes([new[0] | 2]) + new[1:])

    def pmks(self) -> list[bytes]:
        """The PMK of each password taken out with each network name taken
        out, however short."""
        return [pmk(password, name) for password in sorted(self.passwords) for name in sorted(self.names)]


def replace_taken(out: bytearray, taken: Taken, kept: Iterable[range] | None = None) -> int:
    """Every copy of what `taken` holds replaced throughout `out` but in
    `kept` (taken.kept where not given): each MAC and value in every form,
    the longest first, and each PMK zeroed. How many places were changed."""
    kept = list(taken.kept if kept is None else kept)
    changed = 0
    for old, new in sorted(taken.macs.items()):
        for before, after in zip(mac_forms(old), mac_forms(new)):
            changed += replace_all(out, before, after, kept)
    for old, (new, _what) in sorted(taken.values.items(), key=lambda item: -len(item[0])):
        for before, after in zip(text_forms(old), text_forms(new)):
            # Escaped, a value may be longer than what replaces it (a non-ASCII
            # letter's \uXXXX): starred at its own length, never moving the rest.
            changed += replace_all(out, before, after if len(after) == len(before) else b"*" * len(before), kept)
    for key in taken.pmks():
        for before in pmk_forms(key):
            changed += replace_all(out, before, bytes(len(before)), kept)
    return changed


def _found(data: bytes, needle: bytes, kept: list[range]) -> bool:
    """Whether `needle` is in `data` anywhere but starting in `kept`."""
    at = data.find(needle)
    while at >= 0 and needle:
        if not any(at in area for area in kept):
            return True
        at = data.find(needle, at + 1)
    return False


def leftovers(data: bytes, taken: Taken, kept: Iterable[range] = ()) -> list[str]:
    """What of `taken` `data` still holds outside `kept`: each value and MAC
    in every form, a PMK, and what was taken out whole. Named by what it is."""
    kept = list(kept)
    left = {what for old, (_new, what) in taken.values.items()
            if any(_found(data, form, kept) for form in text_forms(old))}
    if any(_found(data, form, kept) for mac in taken.macs for form in mac_forms(mac) if len(form) >= MIN_LEN):
        left.add("a MAC")
    if any(_found(data, form, kept) for key in taken.pmks() for form in pmk_forms(key)):
        left.add("a Wi-Fi key")
    left |= {what for body, what in taken.whole.items() if _found(data, body, kept)}
    return sorted(left)


def check(files: Mapping[str, bytes], taken: Taken) -> None:
    """Every file a readout would send searched for what `taken` holds, the
    flash outside its firmware's code (taken.kept), and the flash by the
    family's own searches too (taken.checks), as another file is by the one it
    has for it (taken.file_checks). Missed where anything is found, naming what
    and in which file, never the value."""
    left = []
    for name, data in files.items():
        found = leftovers(data, taken, taken.kept if name == FLASH else ())
        if name == FLASH:
            found = sorted({*found, *(what for search in taken.checks for what in search(data))})
        elif name in taken.file_checks:
            found = sorted({*found, *taken.file_checks[name](data)})
        left += [what if name == FLASH else f"{what} in {name}" for what in found]
    if left:
        raise Missed(f"the copy still holds {', '.join(left)}: it is not sent")
