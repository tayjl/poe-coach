"""Read gear, gems and build facts out of a PoB2 build XML, and make small edits to it."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

from poecoach.calc.slots import POB_GEAR_SLOTS
from poecoach.ingest.pobcode import PobCodeError, reject_dtd

_DECLARATION = '<?xml version="1.0" encoding="UTF-8"?>\n'
# A start tag, or a span whose look-alike tags must be skipped (comment, CDATA, processing
# instruction). An unclosed span runs to the end, or each later opener would rescan to it.
_MARKUP = re.compile(
    r"""<!--.*?(?:-->|\Z)|<!\[CDATA\[.*?(?:\]\]>|\Z)|<\?.*?(?:\?>|\Z)"""
    r"""|<[^\s<>!?/](?:[^<>"']|"[^"<]*"|'[^'<]*')*>""",
    re.DOTALL,
)
_QUOTED = re.compile(r""""[^"]*"|'[^']*'""")


@dataclass(frozen=True)
class PobGem:
    name: str
    gem_id: str
    level: int | None
    enabled: bool
    quality: int | None = None


@dataclass(frozen=True)
class PobSkill:
    """One socket group."""

    gems: tuple[PobGem, ...]
    main: bool
    enabled: bool


@dataclass(frozen=True)
class GemEdit:
    """A gem the player socketed since the save. Positions count from 0 in file order; a save never
    changes and edits only add, so they stay right for the edits after this one."""

    gem: PobGem
    group: int | None = None  # the socket group it went in; None = a skill with its own
    at: int | None = None  # the gem it took the place of; None = beside the others


@dataclass(frozen=True)
class PobBuild:
    class_name: str
    ascendancy: str
    level: int | None
    tree_version: str | None
    slots: dict[str, str]  # PoB slot name -> raw item text, active item set, filled slots only
    gems: tuple[PobGem, ...]


def _protect(markup: re.Match[str]) -> str:
    if markup[0].startswith(("<!", "<?")):
        return markup[0]

    def keep(value: re.Match[str]) -> str:
        text = value[0].replace("\r\n", "\n").replace("\r", "\n")
        return text.replace("\n", "&#10;").replace("\t", "&#9;")

    return _QUOTED.sub(keep, markup[0])


def parse_root(xml: str) -> ET.Element:
    """The build's root. Line breaks and tabs in attribute values are kept: XML would turn them
    into spaces, but PoB writes them raw (custom mods, two-line quest rewards)."""
    reject_dtd(xml)
    try:
        root = ET.fromstring(_MARKUP.sub(_protect, xml))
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


def _skill_scope(root: ET.Element) -> ET.Element | None:
    skills = root.find("Skills")
    if skills is None:
        return None
    # PoE2 saves nest groups in <SkillSet>; older saves put <Skill> directly under <Skills>.
    scope = _pick(skills, "SkillSet", skills.get("activeSkillSet"))
    return skills if scope is None else scope


def _gem(g: ET.Element) -> PobGem:
    return PobGem(
        name=g.get("nameSpec") or "",
        gem_id=g.get("gemId") or "",
        level=_int(g.get("level")),
        enabled=g.get("enabled") != "false",
        quality=_int(g.get("quality")),
    )


def _gems(root: ET.Element) -> tuple[PobGem, ...]:
    scope = _skill_scope(root)
    return () if scope is None else tuple(_gem(g) for g in scope.iter("Gem"))


def read_skills(xml: str) -> tuple[PobSkill, ...]:
    """The active skill set's socket groups, in file order."""
    root = parse_root(xml)
    scope = _skill_scope(root)
    if scope is None:
        return ()
    groups = scope.findall("Skill")
    build = root.find("Build")
    # mainSocketGroup is a 1-based position; like PoB, missing is 1 and too high is the last.
    main = _int(build.get("mainSocketGroup") if build is not None else None)
    main = min(1 if main is None else main, len(groups))
    return tuple(
        PobSkill(
            gems=tuple(_gem(g) for g in group.findall("Gem")),
            main=n == main,
            # PoB's own rule: a group with neither attribute loads disabled.
            enabled="true" in (group.get("enabled"), group.get("active")),
        )
        for n, group in enumerate(groups, 1)
    )


@dataclass(frozen=True)
class SkillMarks:
    """What the save says about its skills; positions are 1-based file order."""

    groups: tuple[tuple[Mapping[str, str], ...], ...]  # each socket group's <Gem> attributes
    active: tuple[int, ...]  # each group's mainActiveSkill
    main_group: int  # mainSocketGroup as written; missing is 1
    conditions: int  # conditions switched on in the Config


def read_skill_marks(xml: str) -> SkillMarks:
    root = parse_root(xml)
    scope = _skill_scope(root)
    groups = [] if scope is None else scope.findall("Skill")
    build = root.find("Build")
    main = _int(build.get("mainSocketGroup") if build is not None else None)
    return SkillMarks(
        groups=tuple(tuple(g.attrib for g in group.findall("Gem")) for group in groups),
        active=tuple(max(_int(group.get("mainActiveSkill")) or 1, 1) for group in groups),
        main_group=1 if main is None else max(main, 1),
        conditions=sum(
            i.get("boolean") == "true" and (i.get("name") or "").startswith("condition")
            for i in _config_scope(root).findall("Input")
        ),
    )


def active_spec(tree: ET.Element | None) -> ET.Element | None:
    """The <Spec> PoB would show. `activeSpec` is a 1-based position (specs have no id); like
    PoB, too high means the last. Missing or unusable means the first."""
    specs = tree.findall("Spec") if tree is not None else []
    if not specs:
        return None
    active = _int(tree.get("activeSpec")) or 1
    return specs[min(max(active, 1), len(specs)) - 1]


def _tree_version(root: ET.Element) -> str | None:
    spec = active_spec(root.find("Tree"))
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
    # PoB's XML reader does not decode these two entities, so they go back to raw characters.
    # (A literal "&#10;" in a value is written "&amp;#10;" and is not matched.)
    text = ET.tostring(root, encoding="unicode")
    return _DECLARATION + text.replace("&#10;", "\n").replace("&#09;", "\t")


def apply_overrides(xml: str, overrides: dict[str, str], *, mark_hands: bool = False) -> str:
    """Return `xml` with each slot's item in the active item set replaced by the raw item text.

    A fresh <Item> is added and the slot repointed (never edited in place): other item sets and
    other slots may share the old item, and an empty slot has none to edit. `mark_hands` notes
    on <Items> which hand slots were replaced and the item id each had ("Weapon 1:7"), so the
    PoB worker can tell a copied hand from a saved one; PoB ignores the attribute.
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
    hands = []
    for slot_name, raw in overrides.items():
        next_id += 1
        item = ET.Element("Item", id=str(next_id))
        item.text = "\n" + raw.strip() + "\n"
        items.insert(last_item, item)
        last_item += 1
        slot = next((s for s in item_set.findall("Slot") if s.get("name") == slot_name), None)
        if slot is None:
            slot = ET.SubElement(item_set, "Slot", name=slot_name, itemPbURL="")
        if slot_name.startswith("Weapon "):
            hands.append(f"{slot_name}:{slot.get('itemId') or 0}")
        slot.set("itemId", str(next_id))
    if mark_hands and hands:
        items.set("poecoachCaptured", ",".join(hands))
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
            except (ValueError, OverflowError):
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
    spec = active_spec(root.find("Tree"))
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
    """Replace the active <Spec>, or add one. Its jewel <Sockets> are kept, and while the
    ascendancy stays the same so are the chosen node variants and the second ascendancy."""
    root = parse_root(xml)
    tree = root.find("Tree")
    if tree is None:
        tree = ET.SubElement(root, "Tree", activeSpec="1")
    old = active_spec(tree)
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
    overrides = ET.SubElement(new, "Overrides")
    if old is not None and old.get("ascendancyInternalId", "") == spec.ascendancy_internal_id:
        if (second := old.get("secondaryAscendClassId")) is not None:
            new.set("secondaryAscendClassId", second)
        overrides.extend(old.findall("Overrides/VariantOverride"))
    ET.SubElement(overrides, "AttributeOverride").attrib.update(
        {f"{a}Nodes": _ids(spec.attributes.get(a, ())) for a in ("str", "dex", "int")}
    )
    if old is None:
        tree.append(new)
    else:
        tree[list(tree).index(old)] = new
    return _dump(root)


def write_build(
    xml: str,
    *,
    level: int | None = None,
    main_socket_group: int | None = None,
    main_active_skill: int | None = None,
) -> str:
    """Set the <Build> level, main skill group and that group's active skill (1-based);
    `targetVersion` is added when missing and PoB's automatic level mode is switched off."""
    root = parse_root(xml)
    build = root.find("Build")
    if build is None:
        build = ET.Element("Build")
        root.insert(0, build)
    build.attrib.setdefault("targetVersion", "0_1")  # missing: PoB loads a default Ranger
    # In automatic mode PoB replaces the level with its own estimate from the points used.
    if build.get("characterLevelAutoMode") == "true":
        build.set("characterLevelAutoMode", "false")
    if level is not None:
        build.set("level", str(level))
    if main_socket_group is not None:
        build.set("mainSocketGroup", str(main_socket_group))
    if main_active_skill is not None:
        scope = _skill_scope(root)
        groups = [] if scope is None else scope.findall("Skill")
        group = _int(build.get("mainSocketGroup"))
        group = 1 if group is None else group
        # past the saved groups is one PoB adds itself (item-granted): nothing to mark here
        if 0 < group <= len(groups):
            groups[group - 1].set("mainActiveSkill", str(main_active_skill))
    return _dump(root)


_COMPUTED_FROM = frozenset(("Build", "Tree", "Items", "Skills", "Config"))


# what the player typed or pasted: names of sets and groups, notes on slots and gems, item links
_OWN_WORDS = ("title", "label", "note", "itemPbURL")
_ITEM_ID = re.compile(r"^([ \t]*Unique ID:).*$", re.MULTILINE)


def without_ids(item_text: str) -> str:
    """PoB's item text without the id the item has in the game's account. The line itself stays:
    whether there is one decides which quality PoB gives the item."""
    return _ITEM_ID.sub(r"\1 0", item_text)


def without_names(xml: str) -> str:
    """The build without the player: no notes, no traces of the account, no party members, none of
    the names they gave to things. The numbers stay the same, but for buffs from a party
    (`has_party`)."""
    root = parse_root(xml)
    for part in list(root):
        if part.tag not in _COMPUTED_FROM:
            root.remove(part)
    for element in root.iter():
        for name in _OWN_WORDS:
            element.attrib.pop(name, None)
        if element.tag == "Item" and element.text:
            element.text = without_ids(element.text)
    return _dump(root)


def has_party(xml: str) -> bool:
    """Does the save count buffs of party members?"""
    party = parse_root(xml).find("Party")
    return party is not None and len(party) > 0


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
        skill.extend(map(_gem_element, group))
    return _dump(root)


def _gem_element(g: PobGem) -> ET.Element:
    gem = ET.Element("Gem", nameSpec=g.name, level=str(g.level or 1))
    gem.set("quality", str(g.quality or 0))
    gem.set("enabled", "true" if g.enabled else "false")
    gem.set("enableGlobal1", "true")
    gem.set("enableGlobal2", "true")
    if g.gem_id:
        gem.set("gemId", g.gem_id)
    return gem


def edit_groups(
    groups: Sequence[Sequence[PobGem]], edits: Sequence[GemEdit]
) -> tuple[tuple[PobGem, ...], ...]:
    """`groups` after `edits`, by the same rules as `write_gem_edits`."""
    out = [list(g) for g in groups]
    for e in edits:
        if e.group is None:
            out.append([e.gem])
        elif e.at is None:
            out[e.group].append(e.gem)
        else:
            out[e.group][e.at] = e.gem
    return tuple(map(tuple, out))


def write_gem_edits(xml: str, edits: Sequence[GemEdit]) -> str:
    """`xml` with `edits` in its active skill set; all else about its skills stays as saved. An edit
    that doesn't fit the save is left out."""
    if not edits:
        return xml
    root = parse_root(xml)
    scope = _skill_scope(root)
    if scope is None:
        return xml
    for e in edits:
        groups = scope.findall("Skill")
        if e.group is None:
            group = ET.SubElement(scope, "Skill", enabled="true", mainActiveSkill="1")
            group.append(_gem_element(e.gem))
        elif e.group < len(groups):
            group = groups[e.group]
            held = group.findall("Gem")
            if e.at is None:
                group.append(_gem_element(e.gem))
            elif e.at < len(held):
                place = list(group).index(held[e.at])
                group.remove(held[e.at])
                group.insert(place, _gem_element(e.gem))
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
