"""Read gear, gems and build facts out of a PoB2 build XML, and make small edits to it."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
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


def _config_scope(root: ET.Element) -> ET.Element:
    config = root.find("Config")
    if config is None:
        config = ET.SubElement(root, "Config", activeConfigSet="1")
    scope = _pick(config, "ConfigSet", config.get("activeConfigSet"))
    return scope if scope is not None else config


def _set_input(scope: ET.Element, name: str, **value: str) -> None:
    node = next((i for i in scope.findall("Input") if i.get("name") == name), None)
    if node is None:
        node = ET.SubElement(scope, "Input", name=name)
    for stale in ("string", "boolean", "number"):
        node.attrib.pop(stale, None)
    node.attrib.update(value)


def set_resistance_penalty(xml: str, value: int) -> str:
    """Set PoB's own "Elemental Resistance penalty" config (Act 1 0 ... Endgame -60)."""
    root = parse_root(xml)
    _set_input(_config_scope(root), "resistancePenalty", number=str(int(value)))
    return _dump(root)


def resistance_penalty(xml: str) -> int | None:
    """The \"Elemental Resistance penalty\" config the build carries, else None."""
    for i in _config_scope(parse_root(xml)).findall("Input"):
        if i.get("name") == "resistancePenalty" and (n := i.get("number")) is not None:
            try:
                return int(float(n))
            except ValueError:
                return None
    return None


def write_quest_inputs(xml: str, inputs: Mapping[str, str | bool]) -> str:
    """Write each quest config input: a bool as `boolean`, a string as `string`.

    Callers validate keys against data/quests.json first (PoB ignores a mistyped key silently).
    """
    root = parse_root(xml)
    scope = _config_scope(root)
    for name, value in inputs.items():
        if isinstance(value, bool):
            _set_input(scope, name, boolean="true" if value else "false")
        else:
            _set_input(scope, name, string=value)
    return _dump(root)


def quest_inputs(xml: str) -> dict[str, str | bool]:
    """The quest inputs a build already carries (a bool for `boolean`, text for `string`)."""
    out: dict[str, str | bool] = {}
    for i in _config_scope(parse_root(xml)).findall("Input"):
        name = i.get("name") or ""
        if name.startswith("quest"):
            if i.get("boolean") is not None:
                out[name] = i.get("boolean") == "true"
            elif i.get("string") is not None:
                out[name] = i.get("string") or ""
    return out


@dataclass(frozen=True)
class SpecData:
    """The passive-tree choice of a build; PoB's `<Spec>`."""

    class_internal_id: int
    ascendancy_internal_id: str  # "" = not ascended
    tree_version: str
    nodes: tuple[int, ...]
    weapon_sets: Mapping[int, tuple[int, ...]] = field(default_factory=dict)  # 1 | 2 -> nodes
    attributes: Mapping[str, tuple[int, ...]] = field(default_factory=dict)  # str|dex|int -> nodes


def read_spec(xml: str) -> SpecData | None:
    """The active <Spec> of a PoB2 build, or None if it has none. Missing pieces read as empty."""
    root = parse_root(xml)
    tree = root.find("Tree")
    spec = _pick(tree, "Spec", tree.get("activeSpec") if tree is not None else None)
    if spec is None:
        return None

    def ids(el: ET.Element | None, attr: str = "nodes") -> tuple[int, ...]:
        raw = el.get(attr, "") if el is not None else ""
        return tuple(n for part in raw.split(",") if (n := _int(part.strip())) is not None)

    override = spec.find("Overrides/AttributeOverride")
    return SpecData(
        class_internal_id=_int(spec.get("classInternalId") or spec.get("classId")) or 0,
        ascendancy_internal_id=spec.get("ascendancyInternalId", ""),
        tree_version=spec.get("treeVersion", ""),
        nodes=ids(spec),
        weapon_sets={n: ids(spec.find(f"WeaponSet{n}")) for n in (1, 2)},
        attributes={a: ids(override, f"{a}Nodes") for a in ("str", "dex", "int")},
    )


def _ids(nodes: Iterable[int]) -> str:
    return ",".join(str(n) for n in sorted(set(nodes)))


def write_spec(xml: str, spec: SpecData) -> str:
    """Replace the active <Spec> (keeping its jewel <Sockets>), or add one."""
    root = parse_root(xml)
    tree = root.find("Tree")
    if tree is None:
        tree = ET.SubElement(root, "Tree", activeSpec="1")
    old = _pick(tree, "Spec", tree.get("activeSpec"))
    sockets = old.find("Sockets") if old is not None else None
    new = ET.Element(
        "Spec",
        classInternalId=str(spec.class_internal_id),
        ascendancyInternalId=spec.ascendancy_internal_id,
        treeVersion=spec.tree_version,
        masteryEffects="",
        nodes=_ids(spec.nodes),
    )
    for n in (1, 2):
        if spec.weapon_sets.get(n):
            ET.SubElement(new, f"WeaponSet{n}", nodes=_ids(spec.weapon_sets[n]))
    new.append(sockets if sockets is not None else ET.Element("Sockets"))
    # Without an AttributeOverride a bare build reads Life 672 instead of 693 (the free Attribute
    # nodes would all take PoB's default), so it is always written, even empty.
    ET.SubElement(ET.SubElement(new, "Overrides"), "AttributeOverride").attrib.update(
        {f"{a}Nodes": _ids(spec.attributes.get(a, ())) for a in ("str", "dex", "int")}
    )
    if old is None:
        tree.append(new)
    else:
        tree[list(tree).index(old)] = new
    return _dump(root)


def write_build(xml: str, *, level: int | None = None, main_socket_group: int | None = None) -> str:
    """Set the <Build> level and main skill group; `targetVersion` is added when missing."""
    root = parse_root(xml)
    build = root.find("Build")
    if build is None:
        build = ET.Element("Build")
        root.insert(0, build)
    build.attrib.setdefault("targetVersion", "0_1")  # missing: PoB loads a default Ranger
    if level is not None:
        build.set("level", str(level))
    if main_socket_group is not None:
        build.set("mainSocketGroup", str(main_socket_group))
    return _dump(root)


def write_skills(xml: str, groups: Sequence[Sequence[PobGem]]) -> str:
    """Replace the active skill set with `groups` (one <Skill> per socket group).

    Every gem gets `enableGlobal1/2`: without them a bare build reads DPS 1302.0 instead of 1846.1.
    """
    root = parse_root(xml)
    skills = root.find("Skills")
    if skills is None:
        skills = ET.SubElement(root, "Skills", activeSkillSet="1")
    scope = _pick(skills, "SkillSet", skills.get("activeSkillSet"))
    if scope is None:
        scope = ET.SubElement(skills, "SkillSet", id="1")
    for child in list(scope):
        scope.remove(child)
    for group in groups:
        skill = ET.SubElement(scope, "Skill", enabled="true", mainActiveSkill="1")
        for g in group:
            gem = ET.SubElement(skill, "Gem", nameSpec=g.name, level=str(g.level or 1), quality="0")
            gem.set("enabled", "true" if g.enabled else "false")
            gem.set("enableGlobal1", "true")
            gem.set("enableGlobal2", "true")
            if g.gem_id:
                gem.set("gemId", g.gem_id)
    return _dump(root)


def bare_xml() -> str:
    """An empty but loadable skeleton: the parts every composed build fills in."""
    root = ET.Element("PathOfBuilding2")
    ET.SubElement(root, "Build", targetVersion="0_1", level="1", mainSocketGroup="1")
    ET.SubElement(ET.SubElement(root, "Tree", activeSpec="1"), "Spec")
    items = ET.SubElement(root, "Items", activeItemSet="1")
    ET.SubElement(items, "ItemSet", id="1")
    ET.SubElement(ET.SubElement(root, "Skills", activeSkillSet="1"), "SkillSet", id="1")
    ET.SubElement(ET.SubElement(root, "Config", activeConfigSet="1"), "ConfigSet", id="1")
    return _dump(root)
