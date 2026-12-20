"""Turn the item sets of a pasted guide's PoB2 code into guide stages (synthetic `.build` files)."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from xml.etree import ElementTree as ET

from poecoach.calc.slots import build_slot
from poecoach.guide.stages import Family, group_families
from poecoach.ingest.buildfile import BuildFile, PriorityLine, Skill, Slot
from poecoach.ingest.pobxml import parse_root

_BRACES = re.compile(r"^(\{[^}]*\})+")


def _parse_item(text: str) -> tuple[str, str, tuple[str, ...]]:
    """(rarity, name, explicit mod lines) from PoB's item text."""
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    rarity = name = ""
    if lines and lines[0].lower().startswith("rarity:"):
        rarity = lines[0].split(":", 1)[1].strip().upper()
        name = lines[1] if len(lines) > 1 else ""
    mods: list[str] = []
    for i, ln in enumerate(lines):
        if ln.lower().startswith("implicits:") and ln.split(":", 1)[1].strip().isdigit():
            body = lines[i + 1 :]
            mods = [_BRACES.sub("", m).strip() for m in body[int(ln.split(":", 1)[1]) :]]
            break
    return rarity, name, tuple(m for m in mods if m)


def _skills(root: ET.Element) -> tuple[Skill, ...]:
    skills = root.find("Skills")
    if skills is None:
        return ()
    sets = skills.findall("SkillSet")
    scope = next((s for s in sets if s.get("id") == skills.get("activeSkillSet")), None)
    if scope is None:
        scope = sets[0] if sets else skills
    out = []
    for group in scope.findall("Skill"):
        gems = [g.get("gemId") or "" for g in group.findall("Gem") if g.get("enabled") != "false"]
        actives = [g for g in gems if g and "SupportGem" not in g]
        supports = tuple(g for g in gems if g and "SupportGem" in g)
        out.extend(Skill(a, None, supports) for a in actives[:1])
    return tuple(out)


def _slots(items: ET.Element, item_set: ET.Element) -> tuple[Slot, ...]:
    texts = {i.get("id"): (i.text or "") for i in items.findall("Item")}
    out = []
    for s in item_set.findall("Slot"):
        build_id = build_slot(s.get("name") or "")
        text = texts.get(s.get("itemId"), "")
        if build_id is None or not text.strip():
            continue
        rarity, name, mods = _parse_item(text)
        if rarity == "UNIQUE" and name:
            out.append(Slot(build_id, unique_name=name))
        elif rarity == "RARE" and mods:
            prios = tuple(PriorityLine(n, m) for n, m in enumerate(mods, 1))
            out.append(Slot(build_id, priorities=prios))
    return tuple(out)


def pob_guide_builds(xml: str) -> list[BuildFile]:
    """One synthetic BuildFile per <ItemSet>, named by the set title, in file order."""
    root = parse_root(xml)
    items = root.find("Items")
    if items is None:
        return []
    sha = hashlib.sha256(xml.encode("utf-8")).hexdigest()
    build = root.find("Build")
    attrs = build.attrib if build is not None else {}
    skills = _skills(root)
    return [
        BuildFile(
            path=Path(f"pob:{sha[:8]}/{n}"),
            sha256=sha,
            name=item_set.get("title") or "",
            author="",
            link=f"pob:{sha[:8]}",
            ascendancy=attrs.get("ascendClassName", ""),
            skills=skills,
            slots=_slots(items, item_set),
        )
        for n, item_set in enumerate(items.findall("ItemSet"), 1)
    ]


def pob_guide_family(xml: str) -> Family | None:
    families = group_families(pob_guide_builds(xml))
    return families[0] if families else None


def choose_guide(
    build_files_for_char: list[BuildFile], pasted_guide: Family | None, pinned: bool
) -> Family | None:
    """The .build guide wins unless the user pinned the pasted one (or there is no .build)."""
    if pasted_guide is not None and (pinned or not build_files_for_char):
        return pasted_guide
    families = group_families(build_files_for_char)
    if not families:
        return pasted_guide
    return max(families, key=lambda f: len(f.stages))
