"""Slot names: PoE2 Build Planner `.build` inventory ids <-> Path of Building (PoE2) slot names.

PoB's list is `baseSlots` (Classes/ItemsTab.lua:32 in the pinned engine). Real `.build` files use
Weapon1/2, Offhand1/2, Helm1, BodyArmour1, Gloves1, Boots1, Amulet1, Ring1/2, Belt1, Charm1, Flask1.
They put the second flask and charm in Flask1 and Charm1 with a `slot_x`, which ingest/buildfile.py
reads as Flask2 and Charm2/3. Ring3 is inferred, not seen in files.

The weapon-set mapping is confirmed by
the pinned engine: Classes/ImportTab.lua:1410 maps Weapon->"Weapon 1", Offhand->"Weapon 2",
Weapon2->"Weapon 1 Swap", Offhand2->"Weapon 2 Swap", Weapon3->"Weapon 1 Set 3",
Offhand3->"Weapon 2 Set 3".
"""

from __future__ import annotations

# `.build` inventory_id -> PoB slot name. Weapon1/Offhand1 are weapon set 1 (PoB "Weapon 1/2"),
# Weapon2/Offhand2 are weapon set 2 (PoB "... Swap" slots), Weapon3/Offhand3 set 3.
BUILD_TO_POB: dict[str, str] = {
    "Weapon1": "Weapon 1",
    "Offhand1": "Weapon 2",
    "Weapon2": "Weapon 1 Swap",
    "Offhand2": "Weapon 2 Swap",
    "Weapon3": "Weapon 1 Set 3",
    "Offhand3": "Weapon 2 Set 3",
    "Helm1": "Helmet",
    "BodyArmour1": "Body Armour",
    "Gloves1": "Gloves",
    "Boots1": "Boots",
    "Amulet1": "Amulet",
    "Ring1": "Ring 1",
    "Ring2": "Ring 2",
    "Ring3": "Ring 3",
    "Belt1": "Belt",
    "Charm1": "Charm 1",
    "Charm2": "Charm 2",
    "Charm3": "Charm 3",
    "Flask1": "Flask 1",
    "Flask2": "Flask 2",
}
POB_TO_BUILD: dict[str, str] = {v: k for k, v in BUILD_TO_POB.items()}

# PoB's gear slots (baseSlots minus Arm/Leg/Prospero's Coin, which PoE2 characters here don't fill)
# plus the swap weapons.
POB_GEAR_SLOTS: tuple[str, ...] = tuple(POB_TO_BUILD)


# ParsedItem.slot -> the `.build` ids such an item can sit in (ring: both; weapons: every set, the
# n-th entry belonging to weapon set n).
ITEM_SLOT_BUILD_IDS: dict[str, tuple[str, ...]] = {
    "weapon": ("Weapon1", "Weapon2", "Weapon3"),
    "offhand": ("Offhand1", "Offhand2", "Offhand3"),
    "helmet": ("Helm1",),
    "body": ("BodyArmour1",),
    "gloves": ("Gloves1",),
    "boots": ("Boots1",),
    "belt": ("Belt1",),
    "ring": ("Ring1", "Ring2"),
    "amulet": ("Amulet1",),
}


def pob_slot(build_id: str) -> str | None:
    return BUILD_TO_POB.get(build_id)


def build_slot(pob_name: str) -> str | None:
    return POB_TO_BUILD.get(pob_name)
