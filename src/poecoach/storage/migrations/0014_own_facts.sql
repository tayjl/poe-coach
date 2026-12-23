-- 0014: what the player said about a character that has no PoB build. Additive, one row per
-- character. JSON written by core/ownstore.py.
CREATE TABLE own_facts (
    character_id INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE,
    empty_slots  TEXT NOT NULL DEFAULT '[]',     -- [PoB slot]: "nothing worn here"
    gems         TEXT,                           -- {"confirmed": bool, "groups": [[gem]]}: the
                                                 -- player's skills, or only the copied ones
    attributes   TEXT,                           -- {"counts": {"str": n, ...}: how many Attribute
                                                 -- passives give which, "refunds": Attribute
                                                 -- passives refunded until then}
    stale        INTEGER NOT NULL DEFAULT 0      -- 1 = said before the character was remade
);
