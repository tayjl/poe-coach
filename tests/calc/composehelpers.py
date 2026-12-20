"""Jane_Lich's pieces (tests/fixtures/pob/jane_lich.xml) as the composer's inputs."""

from xml.etree import ElementTree

from pobhelpers import FIXTURES

from poecoach.calc.compose import compose_xml
from poecoach.ingest.pobxml import PobGem, SpecData, read_pob_xml

BARE = FIXTURES / "bare_jane_lich.xml"


def jane_pieces() -> dict:
    """Level, tree, gear, skills and main group of Jane_Lich, read from the PoB save."""
    xml = (FIXTURES / "jane_lich.xml").read_text(encoding="utf-8")
    root = ElementTree.fromstring(xml)
    spec = root.find("Tree/Spec")
    attr = spec.find("Overrides/AttributeOverride")

    def ids(text: str | None) -> tuple[int, ...]:
        return tuple(int(n) for n in (text or "").split(",") if n)

    groups = [
        tuple(
            PobGem(
                g.get("nameSpec"), g.get("gemId"), int(g.get("level")), g.get("enabled") == "true"
            )
            for g in skill.findall("Gem")
        )
        for skill in root.find("Skills/SkillSet").findall("Skill")
    ]
    return {
        "level": int(root.find("Build").get("level")),
        "main_socket_group": int(root.find("Build").get("mainSocketGroup")),
        "spec": SpecData(
            class_internal_id=int(spec.get("classInternalId")),
            ascendancy_internal_id=spec.get("ascendancyInternalId"),
            tree_version=spec.get("treeVersion"),
            nodes=ids(spec.get("nodes")),
            weapon_sets={1: ids(spec.find("WeaponSet1").get("nodes"))},
            attributes={
                "str": ids(attr.get("strNodes")),
                "dex": ids(attr.get("dexNodes")),
                "int": ids(attr.get("intNodes")),
            },
        ),
        "items": read_pob_xml(xml).slots,
        "skills": groups,
    }


def jane_bare(**overrides) -> str:
    """Jane_Lich composed with no base XML, every quest not done (as the real save has them)."""
    from poecoach.calc.compose import quest_inputs_by_key

    quests = {k: (False if q.kind == "stat" else "None") for k, q in quest_inputs_by_key().items()}
    return compose_xml(
        **{**jane_pieces(), "quests": quests, "resistance_penalty": -60, **overrides}
    )
