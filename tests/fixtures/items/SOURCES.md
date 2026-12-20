# Item fixtures

`NN_name.txt` is clipboard text, `NN_name.json` the expected `parse_item` result (reviewed by hand
after generation).

Formats were checked against Exiled Exchange 2's parser test items
(`renderer/specs/Parser/items.ts`, https://github.com/Kvan7/Exiled-Exchange-2, MIT) and its issue
tracker. Fixtures 01, 03, 07, 09, 13, 16, 20, 21, 22, 23, 24, 25, 27, 28 are adapted from those
real copies (trimmed, some names/rolls changed); NOTICE should credit Exiled Exchange 2 (MIT).
The others are hand-written in the same layout: rolls are illustrative, base names and mod
wording come from PoB2 v0.26.0 data. 29 and 30 are non-item text.

Unverified against a live 1.0 client: the exact wording of Mirrored and of rune lines in an
advanced copy (EE2's author says runes/enchants carry no advanced header).

gem_essence_drain is a real Skill Gem Ctrl+C copy (no personal data), added for capture (I5): a gem is never stored as worn gear.

The jewel text in tests/core/test_capture.py (`JEWEL`) is SYNTHETIC, not a real copy. Replace it with a real trimmed jewel Ctrl+C copy (and add a fixture file) before relying on the jewel parser.
