"""Ascendancy -> base class. A static table until the tree layout (I9) supplies it.

The Client.txt level line shows the class name before ascending and the ascendancy name after.
"""

from __future__ import annotations

_ASCENDANCIES: dict[str, tuple[str, ...]] = {
    "Warrior": ("Titan", "Warbringer", "Smith of Kitava"),
    "Mercenary": ("Witchhunter", "Gemling Legionnaire", "Tactician"),
    "Ranger": ("Deadeye", "Pathfinder"),
    "Huntress": ("Amazon", "Spirit Walker", "Ritualist"),
    "Duelist": ("Master at Arms", "Knight"),
    "Shadow": ("Assassin", "Infiltrator"),
    "Witch": ("Infernalist", "Blood Mage", "Lich", "Abyssal Lich"),
    "Sorceress": ("Stormweaver", "Chronomancer", "Disciple of Varashta"),
    "Monk": ("Martial Artist", "Invoker", "Acolyte of Chayula"),
    "Druid": ("Oracle", "Shaman"),
}

ASCENDANCY_CLASS: dict[str, str] = {asc: cls for cls, ascs in _ASCENDANCIES.items() for asc in ascs}


def resolve_class(label: str) -> tuple[str, str | None]:
    """(class, ascendancy) for the bracketed name of a level line; unknown labels pass through."""
    cls = ASCENDANCY_CLASS.get(label)
    return (cls, label) if cls else (label, None)
