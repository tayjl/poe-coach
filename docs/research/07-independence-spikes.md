# 07 · Independence spikes S1–S7 (2026-12-20)

Throwaway spikes behind the "app works without PoB open" plan. The code is deleted; what survives is
the worker `tree` op (`calc/worker/headless.lua`, `EngineClient.tree()`) and `tests/perf_targets.py`.
Fixture: `tests/fixtures/pob/jane_lich.xml`; PoB2 0.26 engine, tree `1_0`.

| # | Question | Verdict | Numbers |
|---|---|---|---|
| S1 | Can a bare XML (class, nodes, items, gems) reproduce PoB's stats? | PARTIAL | Life 693, ES 778, EHP 1306.88 exact; DPS 1846.1 only with gem extras (else 1302.0). Warm load 0.30 s |
| S2 | Can tree positions ship as data, no art? | VALIDATED | 5,422 nodes (435 `OnlyImage`), 6,436 edges (2,227 arcs), 0.17 s, 0 image opens, 2.06 MB JSON |
| S3 | Can Qt draw the whole tree in our style? | PARTIAL | 74–81 MB, ≥ 64 fps AA off (26 fps AA on), first paint 402–466 ms, click 24 ms; ~2.5× slower on a busy PC |
| S4 | Is a recalc fast enough to preview? | VALIDATED | Reload 340 ms median / 648 p95; hover `calcFunc{addNodes}` 10.7 ms, equal to a reload within 1e-6 |
| S5 | Can gems be captured by Ctrl+C? | PARTIAL | Name, levels, tags, sockets yes; supports no |
| S6 | Can the log rebuild the tree? | PARTIAL | Lich: 63 regular nodes = budget 63, game shows 0 unspent |
| S7 | Which quest inputs does PoB read? | VALIDATED | 29 entries, 17 config-driven (9 boolean + 8 list) |

## Gotchas (each cost an hour once)
- **Bare builds** need `AttributeOverride` (else Life 672, Int 80 vs 165), `Build level`, items (no items: ES 0), and
  `enableGlobal1/2` on gems plus `mainSocketGroup` for DPS.
- **`targetVersion` or `nodes` missing loads a default Ranger silently** (Life 65 / 634). Missing `classInternalId`
  or `treeVersion` is a hard error. The worker keeps state between loads, so always send a complete build.
- **Quests:** PoB defaults every stat quest to *taken* (Life 748 vs 693 all-off), so write all 17 inputs.
  Key = `"quest" .. Description .. Area .. Info` (`questAct 1ClearfellBeira`); `'` is XML-escaped; a mistyped key is
  ignored silently. A non-numeric `resistancePenalty` fails the whole load; its default is −60.
- **Free Attribute nodes** preview as 0 change: the Str/Dex/Int choice is not in the node. `addNodes` connectivity untested.
- **Gems:** Ctrl+C on a socketed support copies its *parent skill*; supports copy only when unsocketed. Never ask the
  user to unsocket. Gem copy: levels 12 from the gem, 15 total, `Sockets: G G G`.
- **Log:** no login or character-switch line. Per-character signals are the level line, `has been slain`, own chat.
  Party members' level lines interleave, so "last level line of any name" breaks. The roster (`active_builds`) misses
  alts. Allocs and refunds carry no weapon set and no attribute choice. Duplicates and alloc→unalloc→alloc occur: use
  set semantics in log order. Log only covers time since it was created, so seed from the guide or a PoB import.
- **Weapon-set pool is separate** from the main budget: a replay that runs 5 nodes over the regular budget
  is that pool (confirmed in game: assigning weapon-set passives); a level-50 character's replay matched
  the game's 0 unspent exactly.
- **S3:** AA is the cost, not node count; a GL viewport costs 220 MB. Never parse `tree.lua` at startup (~1 s).

## Log line formats (anonymised examples)
```
2026/01/01 10:00:00 111111 abcd1234 [INFO Client 1234] Successfully allocated passive skill id: melee54, name: Example
2026/01/01 10:00:00 111111 abcd1234 [INFO Client 1234] Successfully unallocated passive skill id: strength20, name: Attribute
2026/01/01 10:00:00 111111 abcd1234 [INFO Client 1234] : You have received 2 Passive Skill Points.
2026/01/01 10:00:00 111111 abcd1234 [INFO Client 1234] : You have received 2 Weapon Set Passive Skill Points.
2026/01/01 10:00:00 111111 abcd1234 [INFO Client 1234] : ExampleName (Lich) is now level 24
2026/01/01 10:00:00 111111 abcd1234 [INFO Client 1234] : ExampleName has been slain.
2026/01/01 10:00:00 111111 abcd1234 [INFO Client 1234] : OtherName has joined the area.
2026/01/01 10:00:00 111111 abcd1234 [INFO Client 1234] #ExampleName: hello
2026/01/01 10:00:00 ***** LOG FILE OPENING *****
```
```
ALLOC/UNALLOC  ^Successfully (?:un)?allocated passive skill id: (?P<id>[^,]+), name: (?P<name>.*)$
POINTS         ^: You have received (?P<n>\d+) (?P<ws>Weapon Set )?Passive Skill Points?\.
LEVEL          ^: (?P<name>\S+) \((?P<cls>[^)]+)\) is now level (?P<level>\d+)\s*$   (brackets: class, then ascendancy)
SLAIN          ^: (?P<name>\S+) has been slain\.      PARTY  ^: (?P<name>\S+) has (joined|left) the area\.
CHAT           ^[#$&@%](?P<name>\S+?):                OPENING \*{5} LOG FILE OPENING \*{5}  (no normal prefix)
```
Ids need `[^,]+` (`intelligence35_`, `AscendancyWitch3Notable6_0`, `passive_keystone_unwavering_stance_`).
