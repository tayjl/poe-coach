from pathlib import Path
from xml.etree import ElementTree

FIXTURES = Path(__file__).parent.parent / "fixtures" / "pob"


def item_text(fixture: str, item_id: str) -> str:
    """Raw item text from a PoB build XML fixture, in the form PoB's Item parser takes."""
    root = ElementTree.parse(FIXTURES / fixture).getroot()
    for el in root.iter("Item"):
        if el.get("id") == item_id:
            return "\n".join(ln.strip() for ln in "".join(el.itertext()).strip().splitlines())
    raise KeyError(item_id)


def without_spare(xml: str) -> str:
    """titan_2h without the spare mace in weapon set 2, so a wrong weapon stops his skill."""
    out = xml.replace('<Slot itemId="9" itemPbURL="" name="Weapon 1 Swap"/>', "")
    assert out != xml
    return out
