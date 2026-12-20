"""Read gear, gems and build facts out of a PoB2 build XML, and make small edits to it."""

from __future__ import annotations

from dataclasses import dataclass
from xml.etree import ElementTree as ET

from poecoach.calc.slots import POB_GEAR_SLOTS
from poecoach.ingest.pobcode import PobCodeError, reject_dtd

_DECLARATION = '<?xml version="1.0" encoding="UTF-8"?>\n'


@dataclass(frozen=True)
class PobGem:
    name: str
    gem_id: str
    level: int | None
    enabled: bool


@dataclass(frozen=True)
class PobBuild:
    class_name: str
    ascendancy: str
    level: int | None
    tree_version: str | None
    slots: dict[str, str]  # PoB slot name -> raw item text, active item set, filled slots only
    gems: tuple[PobGem, ...]


def parse_root(xml: str) -> ET.Element:
    reject_dtd(xml)
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        raise PobCodeError("That PoB build is not valid XML.") from None
    if root.tag != "PathOfBuilding2":
        raise PobCodeError("That is not a Path of Building (PoE2) build.")
    return root


def _int(v: str | None) -> int | None:
    try:
        return int(v) if v is not None else None
    except ValueError:
        return None


def _pick(parent: ET.Element | None, tag: str, wanted: str | None) -> ET.Element | None:
    """The child `tag` whose id is `wanted`, else the first one."""
    if parent is None:
        return None
    kids = parent.findall(tag)
    for k in kids:
        if k.get("id") == wanted:
            return k
    return kids[0] if kids else None


def _active_item_set(items: ET.Element | None) -> ET.Element | None:
    return _pick(items, "ItemSet", items.get("activeItemSet") if items is not None else None)


def _slot_items(root: ET.Element) -> dict[str, str]:
    items = root.find("Items")
    item_set = _active_item_set(items)
    if items is None or item_set is None:
        return {}
    texts = {i.get("id"): (i.text or "").strip() for i in items.findall("Item")}
    out: dict[str, str] = {}
    for s in item_set.findall("Slot"):
        text = texts.get(s.get("itemId"))
        if text and s.get("name"):
            out[s.get("name", "")] = text
    return out


def _gems(root: ET.Element) -> tuple[PobGem, ...]:
    skills = root.find("Skills")
    if skills is None:
        return ()
    # PoE2 saves nest groups in <SkillSet>; older saves put <Skill> directly under <Skills>.
    scope = _pick(skills, "SkillSet", skills.get("activeSkillSet"))
    if scope is None:
        scope = skills
    return tuple(
        PobGem(
            name=g.get("nameSpec") or "",
            gem_id=g.get("gemId") or "",
            level=_int(g.get("level")),
            enabled=g.get("enabled") != "false",
        )
        for g in scope.iter("Gem")
    )


def _tree_version(root: ET.Element) -> str | None:
    tree = root.find("Tree")
    if tree is None:
        return None
    specs = tree.findall("Spec")
    active = _int(tree.get("activeSpec")) or 1
    spec = specs[active - 1] if 0 < active <= len(specs) else (specs[0] if specs else None)
    return spec.get("treeVersion") if spec is not None else None


def read_pob_xml(xml: str) -> PobBuild:
    root = parse_root(xml)
    build = root.find("Build")
    attrs = build.attrib if build is not None else {}
    return PobBuild(
        class_name=attrs.get("className", ""),
        ascendancy=attrs.get("ascendClassName", ""),
        level=_int(attrs.get("level")),
        tree_version=_tree_version(root),
        slots=_slot_items(root),
        gems=_gems(root),
    )


def _dump(root: ET.Element) -> str:
    return _DECLARATION + ET.tostring(root, encoding="unicode")


def apply_overrides(xml: str, overrides: dict[str, str]) -> str:
    """Return `xml` with each slot's item in the active item set replaced by the raw item text.

    A fresh <Item> is added and the slot repointed (never edited in place): other item sets and
    other slots may share the old item, and an empty slot has none to edit.
    """
    root = parse_root(xml)
    items = root.find("Items")
    item_set = _active_item_set(items)
    if items is None or item_set is None:
        raise PobCodeError("That PoB build has no items to update.")
    unknown = [s for s in overrides if s not in POB_GEAR_SLOTS]
    if unknown:
        raise ValueError(f"Unknown PoB slot: {unknown[0]}")
    next_id = max((_int(i.get("id")) or 0 for i in items.findall("Item")), default=0)
    last_item = len(items.findall("Item"))
    for slot_name, raw in overrides.items():
        next_id += 1
        item = ET.Element("Item", id=str(next_id))
        item.text = "\n" + raw.strip() + "\n"
        items.insert(last_item, item)
        last_item += 1
        slot = next((s for s in item_set.findall("Slot") if s.get("name") == slot_name), None)
        if slot is None:
            slot = ET.SubElement(item_set, "Slot", name=slot_name, itemPbURL="")
        slot.set("itemId", str(next_id))
    return _dump(root)


def penalty_for_act(act: int | None, endgame: bool = False) -> int:
    """The value of PoB's "Elemental Resistance penalty" list: Act 1 0, -10 per act, Endgame -60.

    Unknown act (None) is treated like PoB's own default, Endgame. Acts past 6 clamp to -60.
    """
    if endgame or act is None:
        return -60
    if act < 1:
        raise ValueError(f"act must be 1 or more, got {act}")
    return -10 * (min(act, 6) - 1)


def set_resistance_penalty(xml: str, value: int) -> str:
    """Set PoB's own "Elemental Resistance penalty" config (Act 1 0 ... Endgame -60)."""
    root = parse_root(xml)
    config = root.find("Config")
    if config is None:
        config = ET.SubElement(root, "Config", activeConfigSet="1")
    scope = _pick(config, "ConfigSet", config.get("activeConfigSet"))
    if scope is None:
        scope = config
    node = next((i for i in scope.findall("Input") if i.get("name") == "resistancePenalty"), None)
    if node is None:
        node = ET.SubElement(scope, "Input", name="resistancePenalty")
    for stale in ("string", "boolean"):
        node.attrib.pop(stale, None)
    node.set("number", str(int(value)))
    return _dump(root)
