"""Decode a pasted Path of Building (PoE2) code into its XML. Never opens links."""

from __future__ import annotations

import base64
import binascii
import re
import zlib
from xml.etree import ElementTree

MAX_INPUT_BYTES = 1_000_000
MAX_XML_BYTES = 8_000_000

LINK_MESSAGE = (
    "poe-coach doesn't open links. Open the page, copy its PoB code, and paste the code here."
)
POE1_MESSAGE = "This is a Path of Exile 1 build."
NOT_POB2_MESSAGE = "This isn't a Path of Building 2 build."

_LINK = re.compile(r"^https?://", re.IGNORECASE)
_RAW_XML = re.compile(r"^(<\?xml|<PathOfBuilding)")


class PobCodeError(ValueError):
    """The pasted text is not a usable PoB2 code; str(e) is safe to show the user."""


def decode_pob_code(text: str, max_input: int = MAX_INPUT_BYTES) -> str:
    """PoB code (or raw XML) -> XML text whose root is <PathOfBuilding2>.

    PoB's own format (Classes/ImportTab.lua:136 export, :263 import in the pinned engine): zlib
    deflate, base64, then "+" -> "-" and "/" -> "_". Import reverses that, so we do too.
    """
    if len(text.encode("utf-8", errors="replace")) > max_input:
        raise PobCodeError("That is too large to be a PoB code (limit 1 MB).")
    s = text.strip()
    if _LINK.match(s):
        raise PobCodeError(LINK_MESSAGE)
    if not s:
        raise PobCodeError("Paste a PoB code first.")
    xml = s if _RAW_XML.match(s) else _inflate(s)
    _check_root(xml)
    return xml


def encode_pob_code(xml: str) -> str:
    raw = base64.b64encode(zlib.compress(xml.encode("utf-8"), 9)).decode("ascii")
    return raw.replace("+", "-").replace("/", "_")


def _inflate(code: str) -> str:
    b64 = re.sub(r"\s+", "", code).replace("-", "+").replace("_", "/")
    b64 += "=" * (-len(b64) % 4)
    try:
        packed = base64.b64decode(b64, validate=True)
        d = zlib.decompressobj()
        data = d.decompress(packed, MAX_XML_BYTES + 1)
    except (binascii.Error, zlib.error):
        raise PobCodeError("That doesn't look like a PoB code.") from None
    if len(data) > MAX_XML_BYTES:
        raise PobCodeError("That PoB code is too large (limit 8 MB unpacked).")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise PobCodeError("That doesn't look like a PoB code.") from None


def reject_dtd(xml: str) -> None:
    """PoB never writes a DOCTYPE or ENTITY; refusing them closes entity-expansion bombs."""
    head = xml.upper()
    if "<!DOCTYPE" in head or "<!ENTITY" in head:
        raise PobCodeError(NOT_POB2_MESSAGE)


def _check_root(xml: str) -> None:
    reject_dtd(xml)
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError:
        raise PobCodeError("That PoB code is not valid build XML.") from None
    if root.tag == "PathOfBuilding":
        raise PobCodeError(POE1_MESSAGE)
    if root.tag != "PathOfBuilding2":
        raise PobCodeError("That is not a Path of Building (PoE2) build.")
