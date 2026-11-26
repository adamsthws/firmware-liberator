"""A page's form filled in and sent as a browser sends it, for a test to act
as a person at the page: the helper's own page, say, its Wi-Fi typed there
(unattended_run.Answer's `page`).

As a browser, the form is read from the page as served (html.parser), and
sent to its `action` by its `method`, form-encoded, in the charset a browser
would choose: the form's accept-charset, or the page's own - its
Content-Type, else its <meta charset> (or http-equiv) - else windows-1252,
what a browser takes for a page that says none. A character that charset
cannot hold goes as a browser sends it, a numeric reference (&#9749;): a
page that lost its <meta charset> so sends a Wi-Fi name other than typed.
Every field keeps its default - a hidden one too, a box checked - unless
filled; a field filled that the form does not have, a value longer than the
field takes, or a required one left empty, is refused, as a person could not
send it; so is a page with no form, as a page cut off before it would be.
"""

from __future__ import annotations

import codecs
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

# What a browser takes a page that names no charset to be in.
DEFAULT_CHARSET = "windows-1252"
# Inputs that send nothing unless they are the button pressed, or a file.
NOT_SENT = {"submit", "button", "reset", "image", "file"}
# The test computer is on the device's network, not the internet: no proxy.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class PageError(Exception):
    """The page cannot be filled in as asked: no form, or a field not there."""


class Field:
    def __init__(self, name: str, value: str, kind: str = "text", maxlength: int | None = None,
                 required: bool = False) -> None:
        self.name, self.value, self.kind, self.maxlength, self.required = name, value, kind, maxlength, required


class Form:
    def __init__(self, action: str, method: str, enctype: str, accept_charset: str) -> None:
        self.action, self.method, self.enctype, self.accept_charset = action, method, enctype, accept_charset
        self.fields: list[Field] = []


class _Reader(HTMLParser):
    """The page's charset as it says it, its forms and their fields, and its text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.charset: str | None = None
        self.forms: list[Form] = []
        self.text: list[str] = []
        self._form: Form | None = None
        self._textarea: Field | None = None
        self._select: Field | None = None
        self._options: list[tuple[str, bool]] = []   # the select's, as (value, selected)
        self._option: tuple[str | None, bool, str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        found = {name: value or "" for name, value in attrs}
        if tag == "meta" and self.charset is None:
            if "charset" in found:
                self.charset = found["charset"].strip()
            elif found.get("http-equiv", "").lower() == "content-type":
                self.charset = charset_of(found.get("content", ""))
        elif tag == "form" and self._form is None:   # a form inside a form is ignored, as by a browser
            self._form = Form(found.get("action", ""), found.get("method", "get").lower() or "get",
                              found.get("enctype", "application/x-www-form-urlencoded").lower(),
                              found.get("accept-charset", ""))
            self.forms.append(self._form)
        elif self._form is None or "disabled" in found:
            return
        elif tag == "input" and found.get("name"):
            kind = found.get("type", "text").lower()
            if kind in NOT_SENT or (kind in ("checkbox", "radio") and "checked" not in found):
                return
            limit = found.get("maxlength", "")
            self._form.fields.append(Field(found["name"], found.get("value", "on" if kind in ("checkbox", "radio")
                                                                   else ""),
                                           kind, int(limit) if limit.isdigit() else None, "required" in found))
        elif tag == "textarea" and found.get("name"):
            limit = found.get("maxlength", "")
            self._textarea = Field(found["name"], "", "textarea", int(limit) if limit.isdigit() else None,
                                   "required" in found)
            self._form.fields.append(self._textarea)
        elif tag == "select" and found.get("name"):
            self._select, self._options = Field(found["name"], "", "select", None, "required" in found), []
            self._form.fields.append(self._select)
        elif tag == "option" and self._select is not None:
            self._end_option()
            self._option = (found.get("value"), "selected" in found, "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self._form = None
        elif tag == "textarea":
            self._textarea = None
        elif tag == "option":
            self._end_option()
        elif tag == "select" and self._select is not None:
            self._end_option()
            # The option selected, else the first: as a browser shows it.
            chosen = [value for value, selected in self._options if selected] or [v for v, _ in self._options]
            self._select.value = chosen[0] if chosen else ""
            self._select = None

    def _end_option(self) -> None:
        if self._option is not None:
            value, selected, words = self._option
            self._options.append((" ".join(words.split()) if value is None else value, selected))
            self._option = None

    def handle_data(self, data: str) -> None:
        self.text.append(data)
        if self._textarea is not None:
            self._textarea.value += data
        if self._option is not None:
            self._option = (*self._option[:2], self._option[2] + data)


def charset_of(content_type: str) -> str | None:
    """The charset a Content-Type names, if any."""
    found = re.search(r"charset\s*=\s*[\"']?([^\"';\s]+)", content_type or "", re.I)
    return found.group(1) if found else None


def known(charset: str | None) -> str | None:
    """`charset` as Python names it, or None for one it does not know."""
    try:
        return codecs.lookup(charset).name if charset else None
    except LookupError:
        return None


def read(body: bytes, content_type: str = "") -> tuple[str, _Reader]:
    """The page's charset, as a browser takes it, and what it holds."""
    # Its own word for it is found reading it as bytes, as a browser's prescan
    # does; then it is read again in that charset.
    said = known(charset_of(content_type))
    if said is None:
        first = _Reader()
        first.feed(body.decode("latin-1"))
        said = known(first.charset)
    charset = said or DEFAULT_CHARSET
    page = _Reader()
    page.feed(body.decode(charset, errors="replace"))
    page.close()
    return charset, page


def encoded(fields: list[tuple[str, str]], charset: str) -> str:
    """The fields form-encoded as a browser does it in `charset`."""
    return "&".join(urllib.parse.quote_plus(name.encode(charset, "xmlcharrefreplace"))
                    + "=" + urllib.parse.quote_plus(value.encode(charset, "xmlcharrefreplace"))
                    for name, value in fields)


def submission(url: str, body: bytes, content_type: str, values: dict[str, str]) -> urllib.request.Request:
    """The request a browser makes for the page at `url` (served as `body`,
    `content_type`) with its first form filled in with `values` and sent."""
    charset, page = read(body, content_type)
    if not page.forms:
        ending = body.decode(charset, errors="replace")[-60:]
        raise PageError(f"no form on the page at {url} ({len(body)} bytes, ending {ending!r})")
    form = page.forms[0]
    names = {field.name for field in form.fields}
    if set(values) - names:
        raise PageError(f"the form at {url} has no field {sorted(set(values) - names)[0]!r} "
                        f"(it has {', '.join(sorted(names)) or 'none'})")
    sent = []
    for field in form.fields:
        value = values.get(field.name, field.value)
        # A browser counts a field's length in UTF-16 units.
        if field.maxlength is not None and len(value.encode("utf-16-le")) // 2 > field.maxlength:
            raise PageError(f"{field.name!r} takes at most {field.maxlength} characters")
        if field.required and not value:
            raise PageError(f"{field.name!r} is required")
        sent.append((field.name, value))
    choice = next((known(name) for name in form.accept_charset.replace(",", " ").split() if known(name)), None)
    data = encoded(sent, choice or charset)
    target = urllib.parse.urljoin(url, form.action)
    if form.method == "post":
        if form.enctype != "application/x-www-form-urlencoded":
            raise PageError(f"the form at {url} is sent as {form.enctype}, which this does not send")
        return urllib.request.Request(target, data=data.encode("ascii"), method="POST", headers={
            "Content-Type": "application/x-www-form-urlencoded", "Referer": url})
    return urllib.request.Request(urllib.parse.urlunsplit(urllib.parse.urlsplit(target)._replace(query=data,
                                                                                                    fragment="")),
                                  headers={"Referer": url})


def fetch(url: str, timeout: float = 10.0) -> tuple[bytes, str]:
    """The page at `url`, and its Content-Type."""
    with _OPENER.open(urllib.request.Request(url), timeout=timeout) as response:
        return response.read(), response.headers.get("Content-Type", "")


def text(body: bytes, content_type: str = "") -> str:
    """What the page says, its markup left out."""
    return " ".join(" ".join(read(body, content_type)[1].text).split())


def fill(url: str, values: dict[str, str], *, wait: float = 60.0, shows: tuple[str, ...] | list[str] = (),
         timeout: float = 10.0) -> tuple[int, str]:
    """The page at `url` loaded - again until it answers, within `wait`
    seconds, as a person reloads one not up yet - its first form filled in
    with `values` and sent: the answer's status and text. PageError where
    the page does not say each of `shows` (regular expressions, on its text),
    or cannot be filled in as asked."""
    deadline = time.monotonic() + wait
    while True:
        try:
            body, content_type = fetch(url, timeout)
            break
        except (urllib.error.URLError, OSError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(2.0)
    said = text(body, content_type)
    for wanted in shows:
        if not re.search(wanted, said):
            raise PageError(f"the page at {url} does not say {wanted!r}: {said[:200]!r}")
    request = submission(url, body, content_type, values)
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
