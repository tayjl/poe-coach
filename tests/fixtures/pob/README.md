# PoB fixtures

Build XMLs (PoB2 `<PathOfBuilding2>`) for `tests/calc`. The worker needs the managed engine; the
`-m pob` tests skip when it is not installed.

## titan_2h.xml
- Source: public build https://pobb.in/-UU8p3Vpyzny (KpShamino, Titan Earthshatter guide, level 96).
  Weapon 1 = Massive Greathammer (two-hand mace), Weapon 2 = tower shield, Weapon 1 Swap = The Hammer of Faith.
- Edits: `includeInFullDPS="true"` on the **Earthshatter** and **Boneshatter** skill groups (all groups
  were `false` in the source, so Full DPS was 0); `treeVersion` 0_5 -> 1_0 because the managed engine
  ships only the 1_0 passive tree (nodes missing from 1_0 are dropped, so its numbers differ from the
  source build's); `lastCharacterHash` blanked.

## titan_2h_tree05.xml
- Same public build as titan_2h.xml (KpShamino, https://pobb.in/-UU8p3Vpyzny), unedited apart from
  `lastCharacterHash` blanked: `treeVersion="0_5"` is kept, so it needs the optional legacy tree add-on.
- Saved Life 3616, CombinedDPS 12109.92. PoB 0.26.0 gives Life 3616 (exact) but CombinedDPS ~12339.8
  (+1.9%, unexplained; likely saved by an older PoB), so tests assert Life only, not DPS.

## jane_lich.xml
- The user's own build (Witch / Lich, level 50, Soul Extraction main skill), decoded from their
  PoB2 export code, re-exported from the exact GUI state they screenshotted (PoB2 0.26.0).
- Edit: `lastCharacterHash` blanked. No account name, email or session fields are present.
- Its saved PlayerStats match the GUI screenshot (Life 693, ES 778, Mana 547, Spirit 100,
  TotalEHP 1306.9, TotalDotDPS 1846.1, Str/Dex/Int 19/24/165). Soul Extraction has `showAverage`, so
  CombinedDPS is 0 by design; the worker's `dps` is TotalDotDPS for it.

## minion_skeletons.xml
- Source: public build https://pobb.in/8tsRgnF1 (Witch / Infernalist, level 100, Skeletal Arsonist main skill).
- Edits: only the active passive spec, item set (and the items it uses), skill set and config set
  kept; saved `PlayerStat`/`MinionStat`/`FullDPSSkill` and the other sections removed; `treeVersion` set
  to 1_0; `lastCharacterHash` blanked; `characterLevelAutoMode` set to false (auto mode loads as level 9).
- This trimmed fixture was relabelled to tree 1_0, so PoB keeps 17 of its 132 nodes; don't use it to compare the page with the engine.

## guide_two_sets.xml
- DERIVED, replace with a real guide export. No real multi-ItemSet PoB2 guide was available (checked the
  fixtures above and the user's PoB2 Builds folder). It is jane_lich.xml with its ItemSet duplicated as
  "Act 1-3" (id 1, Weapon 1 emptied) and "Endgame" (id 2, full). Used by `tests/guide/test_pobguide.py`.

## timeless_kalguur.xml
- Source: public build https://pobb.in/NZ4FKFV7OcJo (Witch / Infernalist, level 95).
- Edits: only the `Build` tag, the active passive spec and its socketed Heroic Tragedy (Kalguur timeless
  jewel) kept. Drawing PoB 0.26.0's tree view with this jewel errors (`PassiveTreeView.lua:1305`).
