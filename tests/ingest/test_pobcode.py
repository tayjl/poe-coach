import base64
import zlib
from pathlib import Path

import pytest

from poecoach.ingest import pobcode
from poecoach.ingest.pobcode import (
    LINK_MESSAGE,
    POE1_MESSAGE,
    PobCodeError,
    decode_pob_code,
    encode_pob_code,
)

FIX = Path(__file__).parent.parent / "fixtures" / "pob"
JANE = (FIX / "jane_lich.xml").read_text(encoding="utf-8")


def test_fixture_code_decodes_to_original_xml():
    code = (FIX / "codes" / "jane_lich.txt").read_text()
    assert decode_pob_code(code) == JANE


def test_round_trip_and_url_safe_alphabet():
    code = encode_pob_code(JANE)
    assert "+" not in code and "/" not in code
    assert decode_pob_code(code) == JANE


def test_whitespace_and_missing_padding_are_tolerated():
    code = encode_pob_code(JANE).rstrip("=")
    wrapped = "\n  " + "\r\n".join(code[i : i + 76] for i in range(0, len(code), 76)) + " \n"
    assert decode_pob_code(wrapped) == JANE


def test_raw_xml_accepted():
    assert decode_pob_code("  " + JANE) == JANE.strip()
    bare = "<PathOfBuilding2><Build/></PathOfBuilding2>"
    assert decode_pob_code(bare) == bare


@pytest.mark.parametrize(
    "link", ["https://pobb.in/abc", "http://pobb.in/abc", "  HTTPS://maxroll.gg/x\n"]
)
def test_links_are_refused_with_exact_message(link):
    with pytest.raises(PobCodeError) as e:
        decode_pob_code(link)
    assert str(e.value) == (
        "poe-coach doesn't open links. Open the page, copy its PoB code, and paste the code here."
    )
    assert str(e.value) == LINK_MESSAGE


def test_poe1_root_refused_for_code_and_raw_xml():
    xml = "<PathOfBuilding><Build/></PathOfBuilding>"
    for text in (xml, encode_pob_code(xml)):
        with pytest.raises(PobCodeError) as e:
            decode_pob_code(text)
        assert str(e.value) == POE1_MESSAGE == "This is a Path of Exile 1 build."


@pytest.mark.parametrize("bad", ["", "   ", "not a code!!", "AAAA", "<?xml version='1.0'?><oops"])
def test_garbage_is_refused(bad):
    with pytest.raises(PobCodeError):
        decode_pob_code(bad)


def test_other_root_refused():
    with pytest.raises(PobCodeError):
        decode_pob_code("<?xml version='1.0'?><Other/>")


def test_input_cap(monkeypatch):
    with pytest.raises(PobCodeError, match="1 MB"):
        decode_pob_code("A" * (pobcode.MAX_INPUT_BYTES + 1))


def test_inflated_cap(monkeypatch):
    monkeypatch.setattr(pobcode, "MAX_XML_BYTES", 1000)
    big = "<PathOfBuilding2>" + "x" * 5000 + "</PathOfBuilding2>"
    packed = base64.b64encode(zlib.compress(big.encode())).decode()
    with pytest.raises(PobCodeError, match="8 MB"):
        decode_pob_code(packed)
    ok = "<PathOfBuilding2>" + "x" * 500 + "</PathOfBuilding2>"
    assert decode_pob_code(encode_pob_code(ok)) == ok


def test_real_size_cap_stops_a_zip_bomb():
    bomb = "<PathOfBuilding2>" + " " * (pobcode.MAX_XML_BYTES + 10) + "</PathOfBuilding2>"
    code = encode_pob_code(bomb)
    assert len(code) < pobcode.MAX_INPUT_BYTES  # small on the wire, huge inflated
    with pytest.raises(PobCodeError, match="8 MB"):
        decode_pob_code(code)


BOMB = (
    '<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
    "<PathOfBuilding2>&b;</PathOfBuilding2>"
)


@pytest.mark.parametrize(
    "bomb",
    [
        BOMB,
        BOMB.replace("DOCTYPE", "doctype"),
        "<PathOfBuilding2><!entity x 'y'></PathOfBuilding2>",
    ],
)
def test_dtd_and_entities_refused(bomb):
    with pytest.raises(PobCodeError, match="isn't a Path of Building 2 build"):
        pobcode.decode_pob_code(bomb)
    with pytest.raises(PobCodeError, match="isn't a Path of Building 2 build"):
        pobcode.decode_pob_code(encode_pob_code(bomb))
