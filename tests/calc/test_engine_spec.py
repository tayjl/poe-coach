"""Writing a build's own tree back changes none of its numbers (`-m pob`)."""

from pathlib import Path

import pytest

from poecoach.ingest.pobxml import parse_root, read_spec, write_spec

pytestmark = pytest.mark.pob
JANE = (Path(__file__).parent.parent / "fixtures" / "pob" / "jane_lich.xml").read_text(
    encoding="utf-8"
)
# Gemling Legionnaire "Implanted Gems": one node, one of three effects picked by an override
VARIANT_NODE, STR_EFFECT = 60287, 32952
PATH = "55536,34882,11641,55582,60287"  # from the ascendancy start to it


def _gemling(xml: str) -> str:
    root = parse_root(xml)
    spec = root.find("Tree/Spec")
    spec.set("classInternalId", "9")
    spec.set("ascendancyInternalId", "Mercenary3")
    spec.set("classId", "4")
    spec.set("ascendClassId", "3")
    spec.set("nodes", PATH)
    overrides = spec.find("Overrides")
    overrides.insert(0, overrides.makeelement("VariantOverride", {}))
    overrides[0].set("nodeId", str(VARIANT_NODE))
    overrides[0].set("effectId", str(STR_EFFECT))
    root.find("Build").set("className", "Mercenary")
    root.find("Build").set("ascendClassName", "Gemling Legionnaire")
    from xml.etree import ElementTree as ET

    return ET.tostring(root, encoding="unicode")


def _numbers(stats):
    return {k: v for k, v in stats.items() if isinstance(v, (int, float))}


@pytest.mark.parametrize("xml", [JANE, _gemling(JANE)], ids=["lich", "variant_node"])
def test_an_unchanged_tree_written_back_keeps_every_number(pob_client, xml):
    before = _numbers(pob_client.load(xml))
    after = _numbers(pob_client.load(write_spec(xml, read_spec(xml))))
    assert after == before


def test_the_variant_override_changes_numbers(pob_client):
    """Guards the case above: without the override the numbers really differ."""
    xml = _gemling(JANE)
    bare = xml.replace(f'effectId="{STR_EFFECT}"', 'effectId="0"')
    assert _numbers(pob_client.load(xml)) != _numbers(pob_client.load(bare))
