# Decision engine: "better or worse?" for this character
Marks: **[C path:line]** checked in code · **[E1-E6]** checked by experiment (experiment scripts not kept; repo worker,
PoB2 v0.26.0 copy, fixtures only) · **[J]** a judgement number, to be tuned (§8) · **[A]** assumed, not checked. Paths are under
`src/poecoach/` unless they start with `tests/` or `PoB:`. Line numbers were re-checked on 2026-12-22 in a tree with uncommitted
work by other builders: check them again before each step. Owner's decisions: §14.

## 0. Summary
**What the player sees.** One answer, one certainty word, one reason. Everything else is detail on demand.

| Answer | Means |
|---|---|
| Better | Wear it. Gains clearly outweigh losses |
| Worse | Keep yours. Losses clearly outweigh gains, or your main skill stops working |
| Trade-off | Both sides are big. Shows the two numbers, e.g. `DPS +13% · EHP -9%` |
| About the same | Nothing moves enough to matter |
| Not yet | Blocked now: level, attributes or Spirit. Says exactly what is short |
| Can't tell | The app lacks something it needs. Says what, and how to fix it |

A unique the guide wants now leads as **Guide pick**, with the build's numbers and warnings on the second line (§7). Certainty is
`Sure` or `Likely`; `Can't tell` has none. Until there are player labels, `Sure` is rare on purpose (§6.1).

**How it is worked out.** PoB swaps the item into the player's own build, so other gear, skills and tree already count. We then
(1) check that the item can be used and nothing breaks, (2) weigh gains against losses, (3) test whether a small error would
change the answer. No AI, no price.

**What is wrong today**
1. One-sided rule: a 4% EHP gain hides a 26% DPS loss, and the card says "Upgrade" [E3; C verdict/decide.py:78].
2. Sceptres are misjudged. PoB's swap treats a sceptre as two-handed and drops the shield. Putting the *same worn* sceptre back
   shows -44% EHP [E4, E6; C PoB:Modules/CalcSetup.lua:1262-1273, PoB:Modules/Data.lua:616 has no Sceptre entry].
3. Unusable items still score. PoB applies an item's stats when Strength, Dexterity, level or Spirit is short [E1, E3].
4. A bow on a mace build gives "No verdict, Rough". The true answer is Worse: the main skill stops [E3].
5. An off-hand checked against a worn staff is counted together with the staff: +7% EHP from an illegal pair [E3].
6. The guide lookup gets off-hand and swap-set uniques wrong (§7, case 10).

## 1. The answer
### 1.1 Three kinds of fact
| Fact | Treatment | Source |
|---|---|---|
| Main skill has no number after the swap, in any weapon set | **Gate**: Worse, "Stops {skill}" | worker `stops` |
| Main skill can't use the item, but another weapon set can use the skill (§14, 2026-12-23) | **Gate**: always Worse, with that set's lower DPS and "{skill} falls back to weapon set 2". Never a gain: a stronger spare weapon is not the item's doing | worker `falls_back` |
| Item level above character level | **Gate**: Not yet | parsed item; PoB ignores it [E1] |
| Str/Dex/Int newly short, for this item, a gem or other gear | **Gate**: Not yet, "14 Dexterity short" | `ReqX` against `X` [E3] |
| Spirit newly short, or shorter than before | **Gate**: Not yet, "an aura turns off" | `SpiritUnreserved` [E1] |
| Resistance falls from at need to below need | **Gate on Better**: becomes Trade-off | `MissingXResist` [E5] |
| DPS of the main skill | **Weighed** | `dps` |
| EHP (life, energy shield, armour, evasion, block, resistances) | **Weighed** | `TotalEHP` |
| Movement speed | **Weighed**, lightly | `EffectiveMovementSpeedMod` [E2] |
| Life and energy shield alone | Noted. Already inside EHP; weighing again counts twice | |
| Resistance already below need that falls 10+ points | Noted, at most Likely | |
| Mana, mana and life regeneration, energy shield recharge, leech, stun threshold, max hit per damage type | Noted. A loss rules out Sure (§6.1) | PoB output keys, readable [E6] |
| Other chosen skills (`extras`) | Noted; one that stops working is a gate like the main skill | [C calc/compare.py:59] |

A gate for level, attributes or Spirit only changes Better and Trade-off. An item that is worse anyway stays Worse (one exception:
a guide unique, §7 case 3). Each shortfall is compared with the shortfall *before* the swap, because a build can already be short
in PoB (Jane's save starts at -20 Spirit [E1]).
### 1.2 The weighing rule
```
score(x)  = weight * ln(1 + pct/100)        only when the step reaches its dead band
gain      = sum of positive scores          loss = -(sum of negative scores)
SAME      gain = 0 and loss = 0
BETTER    gain >= 3 * loss                  WORSE  loss >= 3 * gain
TRADE-OFF otherwise
```

- `ln` makes the rule symmetric: if A beats B, B loses to A. Checked on 11,163 grid points, 0 failures [E5].
- Dead band: 3% for DPS and EHP (today's threshold), 5% for movement [J]. Below that, rolls and rounding decide. It is measured
  as `ln` too, so a gain of 3% and the loss of 2.9% that undoes it both count (since 2026-12-24).
- Ratio 3 [J]: "clearly outweighs". At 2 there are fewer trade-offs and more wrong calls; at 4 the reverse.

| Stage | DPS | EHP | Need, fire/cold/lightning | Why |
|---|---|---|---|---|
| Levelling (campaign) | 1.2 | 0.8 | 35% | Kill speed carries the campaign; dying costs little |
| Early endgame (to level 80) | 0.9 | 1.1 | 60% | Deaths start to cost maps and experience |
| Endgame (80+) | 0.8 | 1.2 | the build's cap | A death costs most; capped resistances are the norm |

Movement weight is 0.5 at every stage. **All numbers in this table are [J]** and stay at these values until labels exist (§8).
Chaos has no need line: EHP already counts it. A need is never above the build's real cap. How much rides on them: with DPS:EHP
weights from 1:3 to 3:1 and ratios 2 to 4, and DPS and EHP each moved ±1 point, the answer stays the same for 35 of 44 fixture
checks and 450 of 560 made-up rares (80%) [E6]. Only the other fifth can be settled by better weights.

**Build type gets no weight of its own.** PoB already makes life, energy shield, crit, ailment and minion stats count only where
they work: +20% crit chance gives 0% to Jane's damage-over-time build and +0.9% to Titan; +1 minion levels gives +14.4% to the
minion build and 0% to the others [E2]. A second build-type weight would count that twice. Build type changes only which DPS is
read: per second, per use, damage over time, or per minion [C calc/worker/headless.lua:141-152].
### 1.3 Decision table (first match wins; replaces decide.py rows 6-13)
This gives the **build answer**. §7 then decides whether the build or the guide leads; it never changes the answer or a number.

| # | Condition | Answer | Certainty |
|---|---|---|---|
| 1 | Same as a worn item | card `WORN`, as today | |
| 2 | Any refusal in §6.2 | Can't tell | |
| 3 | Main skill, or a chosen extra skill, stops in every legal slot | Worse | §6.1 (Sure for the main skill) |
| 4 | Rule 1.2 gives Worse | Worse | §6.1 |
| 5 | Better or Trade-off, but level/attributes/Spirit short | Not yet; `then` holds the answer once fixed | Likely |
| 6 | Better, but a resistance falls below need | Trade-off | Likely |
| 7 | Same, but a resistance rises from below need to need | Better, "Fixes cold" | Likely |
| 8 | otherwise | Better, Trade-off or Same from rule 1.2 | §6.1 |

**Slot choice.** Leave out slots holding a unique the guide wants now, if another legal slot remains. Work out the answer for the
rest. Take the best in the order Better > Trade-off > Not yet > Same > Worse, then by `gain - loss`. This replaces `best()`'s
`max(dps, ehp)` [C calc/compare.py:131-136].
Row 7 has no measured case of its own yet; the other rows ran in the prototype [E5].

## 2. How the build functions
| Question | PoB's part | Our part |
|---|---|---|
| Weapon type the skill needs | Modelled: no DPS number [E3] | Turn it into Worse, not Rough |
| Two-hander against weapon + off hand | Drops an illegal off hand, knows Giant's Blood and similar [C PoB:CalcSetup.lua:1262-1273] | Fix the sceptre; refuse illegal off-hand checks (§3.1) |
| Skill granted by the item | Added on swap [C PoB:CalcSetup.lua:1274-1286] | Note "Grants X". Its worth is unknown unless it is the main skill |
| Skill granted by the item being *removed* | Main skill then has no number | List lost grants the build uses |
| Minions | One minion's DPS | Multiply by the minion limit when both sides have it [A: check `ActiveMinionLimit` in step 4] |
| "While on low life", "if you've killed recently" | Only if ticked in PoB's Configuration | Detect and mark (below) |
| Boss choice | Changes sizes: one ring is -12% EHP against no boss, -15% against a pinnacle boss [E4] | Keep the player's setting; name it in the detail |

**Conditional lines.** PoB parses "20% increased Damage while on Low Life" into a mod with a condition tag, and the tag can be
read [E2]. With the tick off it is worth 0%; with it on, the same ring is +14.3% DPS [E3]. So:
- An unticked condition is never shown as 0. It is listed as "Only counts on low life".
- For player conditions, run the swap once more with the condition on for both items (`override.conditions`, works [E3]). Same
  answer both ways: keep the certainty. Different: Likely, "Better on low life".
- Enemy conditions such as "against chilled enemies" use another tag kind [E2]; the override for them is unproven [A]. Until
  proven: note the line, at most Likely.

**What PoB cannot see:** clear speed, area, comfort, whether a button is ever pressed, and mods its parser does not know (§6).

## 3. Knock-on effects
### 3.1 At once: legal swaps only
- Rings: both slots. One-handers: both weapon slots, if legal. Everything else: its one slot.
- Two-hander: weapon and off hand together. PoB does this already for real two-handers.
- Sceptre: set the slot directly, so the shield stays. Same-item swap then gives 0% / 0% [E2, E4, E6].
- Off-hand while a two-hander is worn, unless PoB's own keystone rules allow the pair: Can't tell, "Needs a one-hand weapon".
- Only the active weapon set is compared. The swap set is noted, not judged.
### 3.2 On request: "What would make this work?"
Offered only when the answer is Trade-off, Not yet, or Worse because of a gate.
- Pairs only, at most 24 PoB calls, stop at the first pair that is Better with no gate. Partners: items copied in the last 7 days
  whose answer was not Worse, plus the other worn ring; at most 6 [J]. Always worded "If you still have {item}".
- The multi-slot swap works, restores the build even after an error, and costs a median of 6-9 ms (p95 13-15) on this PC [E4].

## 4. Fair comparison
| Case | Rule |
|---|---|
| Empty rune sockets, or lower quality than worn | Answer as it is now. Then one more call with the worn item's runes and quality on the new item. If the answer improves: detail "Better with the same runes", certainty Likely |
| Unidentified | Can't tell, "Identify it first". PoB would score the hidden mods as nothing: an unidentified wand ran without an error [E1] |
| Corrupted | Judged as is. Never apply the runes/quality step. Note "Can't be improved" |
| Needs a higher level | Not yet, "Better at level 60". Beyond 15 levels, "Not for a while" (existing limit [C verdict/decide.py:38]) |
| Worn item seen only in an old save | Compare, at most Likely, "Your gear is from level 42" |

## 5. Best stats for this build
- For one slot, append one mod line at a time to the worn item and let PoB show the change. Lines come from PoB's own mod list [C
  PoB:Data/ModItem.lua]: a mid roll of the best tier available at this level, per group that can appear on the slot.
- Order by the score of §1.2, show at most 5, as `Life +11% EHP`. Conditional, unread and utility lines are left out, not shown as
  0%.
- 24 probes took 148-180 ms [E2], load not recorded: measure again under load. Cap at 40. Only when opened or idle, one probe per
  engine lock, cancelled when the build changes. Cache in memory by build, slot, level and engine version.

## 6. Trust
### 6.1 Certainty
Until labels exist, `Sure` never rests on a weight or the ratio. Only two kinds of answer may show it:
1. **The main skill stops** in every legal slot, and the build had a number before.
2. **One-sided**: Better with nothing measured going down, or Worse with nothing measured going up, beyond 0.5% rounding.
   "Measured" is DPS, chosen extra skills, EHP, movement, the five max hits, four resistances, mana, mana and life regeneration,
   energy shield recharge, leech, stun threshold, mana cost per second (higher is worse) and the
   minion limit. A number missing on one side counts as a loss. An unread or conditional line
   that could tip it (on the worn item for Better, on the new item for Worse) also rules it out.

Both also need: the ±1 point test holds; gear at most 5 levels old; Spirit and attributes not already short in the base build; no
known calibration mismatch (`verdict/calibrate.py`). Everything else is `Likely`. Trade-off, Not yet and Same are never Sure.

**How often that is [E6]** (Jane + Titan. Titan's weapon and off-hand swaps drop the shield, §8.3, so treat its share as rough):

| Rule for Sure | 44 fixture checks | 560 made-up rares | Better answers that are Sure (fixtures; made-up) |
|---|---|---|---|
| The earlier draft (±1 test only) | 37 (84%) | 486 (87%) | 4 of 6; 70 of 102 |
| One-sided on DPS, EHP, movement, resistances, max hits only | 22 (50%) | 279 (50%) | 4 of 6; 60 of 102 |
| **This rule**, before looking at item lines | 12 (27%) | 112 (20%) | 1 of 6; 3 of 102 |
| **This rule**, with a crude text check of item lines | 9 (20%) | 20 (4%) | 0 of 6; 3 of 102 |

The real figure should land between the last two rows once PoB's own unread and condition facts arrive (step 4) [A].
- The second rule is unsafe: Titan's worn ring has life leech, which DPS and EHP do not show.
- **Is it useful?** For "keep yours", yes. For "wear it", hardly ever: almost every real swap loses something. So `Likely` is the
  normal word, the card must read well with it, and `Sure` is a bonus. That is honest and needs no apology on the card.
- After labels meet §8.2, Sure may widen to answers that hold across the whole weight range of §1.2 (about 80%), not before.
### 6.2 The app must refuse (Can't tell + one fix)
1. Unidentified item. 2. No build or gear known, or that slot's worn item is unknown. 3. Main skill unknown or needs choosing.
4. PoB missing, failed, timed out, or on a tree version it lacks. 5. PoB does not know the base.
6. Off-hand against a two-hander. 7. A unique with an unread line, or that grants a skill or keystone the build or guide uses and
   PoB gives no number for (if the guide wants it now, §7 cases 4 and 5 apply). 8. Base build has no DPS number.

**Rough goes away as a verdict (decided, §14).** Without PoB numbers there is no Better or Worse, only Can't tell plus the guide's
line. `score_item`'s match count may still order things in lists.
### 6.3 When an old answer expires
An answer holds for one state of the character. `verdict_basis` already covers pair, cleared gear and main skill, worn gear, build
and act [C core/services.py:1721-1729], and `check_item` drops a card whose basis changed [C core/services.py:1524]. **Level is
missing**, so "Not yet, level 60" stays after level 60. Add it. A changed worn item is still confirmed by the player first
(`CardStatus.WORN` with a conflict): judging against the wrong worn item is the easiest way to be confidently wrong.

## 7. Guide against build (decided, §14)
**A unique the guide wants now leads. For everything else the engine leads and the guide's line sits under it.** Never merge the
two into one score. The certainty word always belongs to the build answer, not to the guide.

| # | Case | Leads | Second line |
|---|---|---|---|
| 1 | Guide unique, wanted now, usable | **Guide pick** | Build answer and both numbers, always: `Better · DPS +4% · EHP -1%`; Worse and Trade-off show as a warning |
| 2 | Same, but it stops the main skill | **Guide pick** | Plain warning: `Stops Earthshatter`. Guide uniques can come with a skill change, so the lead stays |
| 3 | Wanted now, but level, attributes or Spirit is short | **Not yet**, `Needs level 60` | `Guide pick once you can use it`. Never "wear it". Also when its numbers are worse |
| 4 | Wanted now, no PoB numbers | **Guide pick** | `Can't check your build: {reason}`. Level is still checked from the item text; attributes and Spirit are named as unchecked |
| 5 | Wanted now, has a line PoB can't read | **Guide pick** | Numbers plus `PoB doesn't count: {line}`, at most Likely |
| 6 | Wanted later | Build answer | `Guide: from Act 4, keep it`. Always shown, so Worse never reads as "sell it" |
| 7 | From an earlier stage | Build answer | `Your guide replaced this after Act 2` |
| 8 | Already worn | Card `WORN`, as today | Other rolls of a worn unique: today's "Replace?" question first [C verdict/worn.py:52-82]. If judged, two copies of one unique are compared by the build answer |
| 9 | Any other item, against a **worn** unique the guide wants now, answer Better, Trade-off or Same | **Keep your guide pick** | `Replaces {unique}` and the build answer with both numbers. Worse and Not yet lead as normal, with the note |
| 10 | Guide unique for another hand or weapon set | One-hander listed for either hand of the active set: case 1. Listed for the swap set: **Guide pick** naming that set | Swap set: `Not compared: other weapon set`. No numbers from the wrong slot |
| 11 | Rare or magic item that matches the guide's priorities | Build answer | `Guide: matches 3 of 4` |
| 12 | Both items are uniques the guide wants now, and no other slot is free | Build answer | Both named as guide picks |

**Why case 9 leads with the guide.** The owner said guide uniques "should override". If the engine led here, a rare would say
Better against the worn unique, and the unique, copied back, would say Guide pick: two opposite answers for one pair. PoB also
undervalues what a unique enables, which is why the guide overrides at all. The cost: a truly better rare does not get the
headline, so its numbers stay in plain sight. It is one row, so it can be switched. With rings the free slot is judged first
(§1.3), so this shows only when needed.

**Two lookup faults found [C guide/lookup.py:14-24, core/services.py:1503, 3628-3630]:** a one-hander is looked up as `Weapon`
only, so a guide listing it under `Offhand1` gives "not listed"; and `Weapon2` (the swap set [C calc/slots.py:14-19]) matches as
"now" although only set 1 is compared. Fixed in step 5.

## 8. Proof, without a panel of players
### 8.1 What each kind of evidence can show (never taken from our own rule)
| Evidence | Proves | Does not prove |
|---|---|---|
| **Logic cases**: same item = no change; one useful line removed is never Better; swapping back mirrors the answer; wrong weapon class stops the skill; no worse on anything and better on something = Better | Swaps, gates, slot choice, symmetry, the Sure rule | The weights |
| **PoB by the long way**: write the item into the XML, load fresh, read the numbers. Five Jane swaps matched exactly [E2] | The fast swap equals PoB | That PoB is right, or our rule |
| **In-game sheet**: the owner notes life, energy shield, resistances and Spirit before and after a few real swaps | PoB's inputs match the game | DPS, EHP, the rule |
| **Guide gear order**: a guide PoB code with several item sets; in the later stage's build, its later item should rarely be Worse than its earlier one | Finds gross weight errors | Authors plan around whole sets, budgets and levels: a rate to look at, never a label |
| **PoB codes the user supplies**: two saves of one character over time | What a player chose to wear | They may have followed our card, the guide or a price. Weak evidence only |
| **People's blind choices** (§8.4) | The weights, ratio and dead bands: how much EHP a player gives up for DPS | |

First run of the logic cases: 86 poorer copies of worn items (one line removed) gave 0 Better or Trade-off and 0 failed mirrors.
Same worn item back in its slot: 0/0 for every item PoB can read when the slot is set directly; today's path gives -44% EHP for
the minion sceptre [E6]. No scraping: only files and codes the user gives us, or fixtures already in the repo. No real multi-set
guide code is among the fixtures; `guide_two_sets.xml` is derived [C tests/fixtures/pob/README.md], so the guide-order check waits
for a real one.
### 8.2 Measures and bars
| Measure | Bar | Needs people |
|---|---|---|
| Logic cases, and slow path = fast path | 100% | no |
| Sure answers that change when weights go 1:3 to 3:1 or ratio 2 to 4 | 0 | no |
| Trade-off share on fixtures and made-up rares | at most 25% (now 30 of 604, 5% [E6]) | no |
| Can't tell, where PoB and gear are present | at most 10% | no |
| **Confidently wrong**: Sure Better when blind labels say Worse, or the reverse | **0**. 0 of 100 labelled Sure answers means under about 3%, 0 of 300 under about 1% (95% confidence) | **yes** |
| Wrong direction at any certainty | at most 3% | **yes** |

The bars without people gate a release. The bars with people gate two things only: any public accuracy claim, and widening `Sure`.
**No accuracy claim, in the app or outside, before the label bars are met**, and then only the figure the labels support.
### 8.3 Coverage
- **Have:** Jane (damage over time, level 50), Titan (two-hand melee, 96), minions (100), 30 item texts, and traps for
  unidentified, corrupted, level, attributes and wrong weapon.
- **Missing:** builds at levels 10-35 and 65-80; bow, crossbow, crit attack, dual wield, energy shield endgame; a full minion
  build; shields, quivers, a guide unique that enables a build, conditional mods from real copies.
- **Unsafe, logic cases only:** `titan_2h` lost Giant's Blood in the tree conversion, so its hammer + shield is an illegal pair
  [E2, E4]. `minion_skeletons` keeps 17 of 132 nodes, its Spirit is far below zero, and four armour pieces give "unknown item
  base" [E2].
- Made-up rares (PoB's own mods, tiers and weights [E6]) add volume, not realism.
### 8.4 Real labels later: smallest route (placed as step 10, not built now)
- In a public test version, an opt-in setting, off by default: "Help check our answers".
- **Blind first.** On about 1 check in 10 [J], picked at random *before* the answer is known, the card asks "Which would you
  wear?" (new, worn, can't say) with the items and PoB's numbers, and shows our answer only after the tap or a skip. Only these
  count as labels.
- "Was this right?" after a shown answer finds bugs. It never counts as a label, because our answer has already swayed it.
- Stored locally: item texts, PoB's numbers, stage, level, main skill, choice, versions. No character or account name. The app
  sends nothing: the player makes a file, sees all of it, and shares it by their own action.
- For the bar: at least 20 players, at most 10 labels each [J], at least half from the contested fifth (§1.2). Split choices count
  as Trade-off. Tune on two thirds of the players, report on the rest, and keep a change only if it improves the rest.

## 9. Speed
- The first answer costs the same PoB calls as today: 1 per legal slot (2 for rings and one-handers) plus the extra skills. The
  certainty checks (§2, §4) add at most 4 for the chosen slot, right after. Quick card today: 64-172 ms at 56-94% load (earlier
  brief); its p95 may not rise by more than 10 ms.
- The certainty shown first is `Likely` until the checks finish, and only then may become `Sure`. It never goes from Better to
  Worse on screen.

## 10. Worked examples
Today = repo code. New = the prototype of §1 with §6.1's Sure rule [E3, E5, E6]. Stage: Jane levelling, others endgame.

| # | Character, item | DPS / EHP | Today | New |
|---|---|---|---|---|
| 1 | Jane, rare staff (08) | -25.9 / +4.1 | **Upgrade**, "+4% EHP" | **Worse**, Likely |
| 2 | Jane, rare belt (18) | 0 / +15.1 | Sidegrade, "opens a 93% fire gap" | Better, Likely; fire and cold -13 |
| 3 | Jane, corrupted body (12) | 0 / +13.6 | Sidegrade, "opens a gap" | Not yet: level 60, 43 Dex and 119 Spirit short |
| 4 | Jane, spell-level ring (made up) | Ring 1 +22.1 / -8.1; Ring 2 +22.1 / 0 | Sidegrade in Ring 1 | Better in Ring 2, Likely |
| 5 | Titan, rare bow (24) | no DPS | No verdict, Rough | Worse, "Stops Earthshatter", **Sure** |
| 6 | Titan, damage ring (made up) | +13.2 / -8.5 | **Upgrade** | **Trade-off**, both numbers |
| 7 | Titan, unique ring (20), not in the guide | +4.9 / -16.4 | Sidegrade, "Better, but..." | Worse, Likely; lightning 23 under cap |
| 8 | Minion, the worn sceptre again | real 0 / 0; today's swap 0 / -44.2 | hidden by "worn" | card `WORN`; numbers 0 / 0 |
| 9 | Minion, rare amulet (03) | -31.2 / +29.1 | **Upgrade**, "+29% EHP" | Not yet, then Trade-off; 14 Dex short |
| 10 | Item 7, guide wants it now | +4.9 / -16.4 | Guide pick, no warning | **Guide pick**; warning: Worse now, both numbers |
| 11 | Item 7, guide wants it from Act 4 | +4.9 / -16.4 | Keep for later | Worse, Likely; "Guide: from Act 4, keep it" |
| 12 | A guide bow on Titan, wanted now | no DPS | Guide pick, Rough | **Guide pick**; warning: Stops Earthshatter |
| 13 | A guide unique for level 60, Jane is 50 | any | Keep for later | **Not yet**, needs level 60; "Guide pick once you can use it" |
| 14 | Item 2, if the guide wants the worn belt now | 0 / +15.1 | Sidegrade | **Keep your guide pick**; "Replaces Midnight Braid", Better, both numbers |

Rows 10-14 are worked out from the code and §7, not run. Row 9's Spirit figure is not usable (§8.3). The owner's earlier case, +4%
DPS and -30% EHP, gives Worse at every stage.

## 11. Contract (written once; steps refer to it)
`core/models.py`, schema `poecoach/5`; /1 to /4 stay readable (`answer` = None).

```python
class Outcome(StrEnum):   BETTER="better"; WORSE="worse"; SAME="same"; TRADE_OFF="trade_off"; NOT_YET="not_yet"; CANT_TELL="cant_tell"
class Certainty(StrEnum): SURE="sure"; LIKELY="likely"
class Lead(StrEnum):      BUILD="build"; GUIDE_PICK="guide_pick"; GUIDE_KEEP="guide_keep"   # §7; GUIDE_KEEP = case 9

class Finding(_Model):
    code: str                     # skill_stops | level | attribute | spirit | resist_below_need | resist_drop | mana | side_loss | extra_skill |
                                  # condition | worn_condition | unread | close_call | old_gear | runes | grants | no_build | no_engine | main_skill | other_set | ...
    role: str                     # gate | weighed | note | refuse
    subject: str | None = None    # "fire", "dex", "Earthshatter", "low life"
    before: float | None = None   # None = unknown, never 0
    after: float | None = None
    need: float | None = None
class Answer(_Model):
    outcome: Outcome                      # always the build's answer, whoever leads
    lead: Lead = Lead.BUILD
    certainty: Certainty | None = None    # of the outcome; None only for cant_tell
    slot: str | None = None
    then: Outcome | None = None           # for not_yet: the answer once fixed (may be worse in §7 case 3)
    findings: tuple[Finding, ...] = ()    # most important first; [0] is the reason on the card
    move_pct: float | None = None
    guide: str | None = None              # now | later | earlier | not_listed
    replaces_guide: str | None = None     # name of the worn guide pick this would replace
    checks_done: bool = False             # certainty checks finished
```

- `Verdict.answer: Answer | None = None`. `dps_pct`, `ehp_pct`, `res_*` stay where they are.
- `Verdict.kind` is derived until the UI has moved: better->upgrade, worse->skip, same and trade_off->sidegrade, not_yet->later,
  cant_tell->unknown; then lead guide_pick->`guide_pick`, guide_keep->`sidegrade`. No new `fix_resists`; the value stays readable.
- Worker `eval_item` gains `swaps: [{slot, text|null}]` (null empties a slot) and `conditions: [str]`. `slot` + `text` still work.
  Build every item *before* touching a slot, calculate in `pcall`, always restore.
- New worker keys in `EXTRA_KEYS` (absent stays absent): `SpiritUnreserved`, `EffectiveMovementSpeedMod`, `ManaPerSecondCost`,
  `ManaRegenRecovery`, `LifeRegenRecovery`, `LifeLeechRateTotal`, `EnergyShieldRecharge`, `StunThreshold`, `ActiveMinionLimit`;
  plus `item: {unread: [line], conditions: [name], grants: [skill]}` for the new and the worn item.
- **Database: no change.** `evaluations.verdict_json` holds the whole Verdict [C core/services.py:3668-3710] and old rows stay
  readable. The project rule asks for a migration with a version bump; here that is the reader for /4.

**Delete:** `best()`'s one-sided key; decide.py rows 6-13 and `FIX_RESIST_POINTS`; the Upgrade/Sidegrade/Fix resists outcomes and
`UPGRADE_*` limits in `verdict/score.py`; `rough_fallback`; the `Rough` chip; the "opens a 93% gap" wording.
**Leave alone:** `match_worn`, `mainskill.py`, `calibrate.py`, `compose.py`, `calc/heuristic.py`, pricing, card placement, keys.

## 12. Risks
| Risk | Answer |
|---|---|
| The weights are opinion and nobody can label them yet | Marked [J]; 80% of answers do not turn on them [E6]; the rest say Likely; no accuracy claim |
| `Sure` is so rare that players miss it | Expected (§6.1). `Likely` is the normal word; never loosen Sure to look better |
| A guide unique leads although it is worse now | The owner's rule. Numbers and warnings are always on the second line, never behind "detail" |
| PoB itself is wrong or behind a patch | We can only be as right as PoB. Show the engine version; calibration lowers certainty |

## 13. Build steps
**State (2026-12-23): steps 1 to 9 are built; step 10 waits for a public test version.** Where the code differs from the text below:
- Step 7 lives in `verdict/certainty.py`, called through `Services.finish_checks` after the first answer is on screen. Not proven:
  "p95 rises by at most 10 ms under load".
- Step 8 is `calc/statrank.py`; the player opens it with "Best stats" on a pinned item on the Character page.
- Step 9 is `calc/pairs_search.py`; "What would make this work?" is in the pinned card's detail. Its partners are the items copied
  in the last 7 days whose answer wasn't Worse or Can't tell, at most 6 (`Services._partners`).
Every step also runs `uv run ruff check . && uv run ruff format --check .` and `uv run pytest -q`.
### Step 1: stop the one-sided "Upgrade" (backend; stands alone, no schema or UI change)
- Files: `calc/compare.py:131-136` (`best`), `verdict/decide.py:78, 93-101, 112-143`, `core/services.py:3608-3652` (`_judge`),
  tests beside them.
- Add a pure `weigh(dps_pct, ehp_pct)` in `calc/compare.py` with §1.2's rule and **equal weights**. `is_up` = Better. `best()`
  orders by answer, then net. New row after row 9: Trade-off -> existing kind `sidegrade`, code `trade_off`, reason "+13% DPS, -9%
  EHP."
- Guide unique now (row 3): kind stays `guide_pick`; warn whenever `weigh` gives Worse **or Trade-off**, not only when both are at
  -3%. Row 4 (level too low) stays `later`. Attribute and Spirit checks need step 4.
- Worn guide unique: `_judge` looks up the compared unique with `guide_status`; if "now" and the answer is Better, Trade-off or
  Same -> kind `sidegrade`, code `replaces_guide_pick`. Put "Replaces your guide pick {name}." in `warnings`: the card hides
  `reason` when it shows number chips [C ui/card.py `reason_label.setVisible(not has_deltas ...)`].
- `best()` does not yet avoid a slot holding a guide pick (§1.3); that comes in step 5.
- Row 5 (wanted later) keeps its headline "Keep for later" until step 5. This is the one gap to §7: today's word for Worse is
  "Skip", which would tell the player to drop an item the guide needs.
- Accept: +4/-30 -> `skip`; -25.9/+4.1 -> `skip`; +4.9/-16.4 -> `skip`; +13.2/-8.5 and -31.2/+29.1 -> `sidegrade`/`trade_off`;
  +5/-2.1 and 0/+9.4 -> `upgrade`; slots (+22.1/-8.1, +22.1/0) -> the second. With guide "now": -9/-4, -9/+2 and +13/-9 all stay
  `guide_pick` **with** a warning, +4/-1 without. A matching rare at -9/-4 is `skip`. +12/0 against a worn guide pick is
  `replaces_guide_pick` with the warning.
- Existing tests that must change: `test_best_takes_the_larger_of_dps_or_ehp_gain` (+6/-3 against -1/+4 now picks the second) and
  the `only_dps` lines of `test_row3_guide_pick_still_wins_over_a_clearly_better_worn_item`. By reading, the other guide tests
  keep passing; not run.
- Verify: `uv run pytest -q tests/verdict/test_decide.py tests/calc/test_compare.py tests/core/test_services.py`
### Step 2: make every swap legal (backend)
- Files: `calc/worker/headless.lua:341-368` (`eval_item`; no-number errors at 220-221), `calc/engine.py:33, 124`,
  `calc/compare.py:32-43, 90-128`, `core/services.py:1503, 1512-1517, 1530-1541, 1594-1599`, `verdict/decide.py` (rows 3 and 6),
  `tests/calc/fake_worker.py`.
- `swaps` op (§11). Sceptres use it; compute the base numbers for `extras` before setting a slot. Off-hand against a two-hander is
  refused.
- No DPS in every slot, when the base build had a number: not an engine error any more, but "stops {skill}". Guide unique now ->
  `guide_pick` with the warning "Stops {skill}."; anything else -> `skip`, "Stops {skill}." A base build without a number stays an
  error. The two worker messages share a prefix, so tell them apart by a code, not by `startswith`.
- Accept: every worn item PoB can read, put back in its own slot, gives 0.0/0.0 on Jane and the minion build, sceptre included; a
  bow on Titan is `skip`, and `guide_pick` + warning when the guide wants it now; base stats are identical after a failed swap;
  staff + focus is refused.
- Verify: `uv run pytest -q -m pob tests/calc && uv run pytest -q tests/verdict tests/core/test_services.py`
### Step 3: the proof that needs no people (backend)
- Files: new `tests/fixtures/verdicts/*.json` (character, item, slot, expected, where the expectation comes from),
  `tests/verdict/test_benchmark.py`.
- Logic cases of §8.1 on every fixture, the slow-path comparison, the numeric examples of §10, seeded
  made-up rares for the shares in §8.2. Print the "no people" rows of that table.
- Accept: logic cases pass, and the same-sceptre case fails if step 2 is undone; examples that need step 5 are strict expected
  failures until then; no case takes its expectation from our own rule; unsafe fixtures are logic-only.
- Verify: `uv run pytest -q -m pob tests/verdict/test_benchmark.py -s`
### Step 4: facts from PoB (backend)
- Files: `calc/worker/headless.lua:99-104` (`EXTRA_KEYS`) and `item` facts, `calc/compare.py` (`SlotDelta`), tests.
- Accept: the new keys of §11 arrive; a missing key stays None; Jane with the Strength body armour reports 106 Strength short and
  a larger Spirit shortfall; "while on Low Life" is listed as a condition; confirm or reject the minion limit.
- Verify: `uv run pytest -q -m pob tests/calc/test_compare.py tests/calc/test_engine_skills.py`
### Step 5: the new answer (backend)
- Files: new `verdict/answer.py` (pure: §1, §6, §7), `verdict/decide.py` (mapping only), `guide/lookup.py` (hand and weapon set,
  case 10), `core/models.py`, `core/services.py` (`_judge`, `verdict_basis` + level), `verdict/score.py`, `cli/`.
- Accept: every example in §10 gives the New column; one test per case of §7; the same pair never gets opposite leads when swapped
  (cases 1 and 9); a blocked guide unique never has lead `guide_pick`; no PoB numbers never gives Better or Worse; Sure appears
  only as §6.1 allows and never changes with the weights; levelling up expires a Not yet card; /1 to /4 JSON still loads; every
  constant sits in one table with its reason. Until step 7, an item with empty sockets, lower quality or a conditional line is at
  most Likely.
- Verify: `uv run pytest -q tests/verdict tests/core tests/guide tests/test_cli.py && uv run pytest -q -m pob
  tests/verdict/test_benchmark.py`
### Step 6: UI spec, then the card (ui-designer, then frontend)
- The spec receives `Answer` (§11) and §7's table, and decides wording, colour, layout and what sits behind "detail". It must
  cover six answers, three leads, two certainty words with `Likely` as the normal one, a missing number, and the pending state
  before `checks_done`. Fixed by the owner: with lead `guide_pick`, the build's numbers and warnings are always visible, never
  behind "detail".
- Files: `ui/card.py`, `ui/lootlist.py`, `ui/loot.py`, `ui/theme.py`. Start after the current `ui/card.py` work has landed.
- Accept: every answer and lead renders; no number shown as 0 when unknown; the Loot filters still find old rows.
- Verify: `uv run pytest -q tests/ui/test_card.py tests/ui/test_verdict_card.py tests/ui/test_lootlist.py`
### Step 7: certainty checks (backend)
- Files: `core/services.py` (second pass after `check_item`), `verdict/answer.py`, `calc/compare.py`.
- Accept: the first card's p95 rises by at most 10 ms under load; the second pass never flips Better and Worse; Jane's low-life
  ring reads "Better on low life", not 0%.
- Verify: `uv run pytest -q tests/core/test_services.py && uv run pytest -q -m pob tests/verdict`
### Step 8: best stats for this build (backend, then ui-designer and frontend)
- Files: worker op `mod_groups`, new `calc/statrank.py`, `core/services.py`; then the page the spec names.
- Accept: Jane's list has no crit; the minion list has minion levels near the top; a copied item waits for at most one probe; the
  cache empties when the build changes.
- Verify: `uv run pytest -q -m pob tests/calc/test_statrank.py`
### Step 9: "what would make this work?" (backend, then ui-designer and frontend)
- Files: new `calc/pairs_search.py`, `core/services.py`; then the card detail.
- Accept: at most 24 calls; finds a made-up two-ring fix; says "If you still have"; cancels on a new copy.
- Verify: `uv run pytest -q -m pob tests/calc/test_pairs_search.py`
### Step 10: blind labels from a public test version (later; own brief: architect, ui-designer, backend, frontend)
- Not before steps 1-7 have shipped. Follows §8.4. Meanwhile add the missing builds and items of §8.3 as codes come in.
- Accept: off by default; nothing leaves the PC without the player's own action; our answer is never shown before a blind choice;
  tuning and reporting use different players. Until every bar in §8.2 is met: Sure stays as §6.1 and no accuracy claim is made.


## 14. Decided (owner, 2026-12-22)
| Question | Owner's words | What it means here |
|---|---|---|
| Who leads when guide and build disagree? | "uniques from guides should override, but everything else should prioritise the engine." | §7. Refines §9.1 of 2026-12-20: only uniques wanted now lead, and the build's numbers always show |
| No PoB numbers: rough answer or "Can't tell"? | "sure, show can't tell." | §6.2: Can't tell, the guide's line and one fix. Rough goes in step 5 |
| Who labels the benchmark? | "i don't unfortunately" (knows no experienced players) | §8: proof without people first, limited Sure (§6.1), blind opt-in labels later (step 10), no accuracy claim until then |
| Wrong weapon, but the skill still works from the other weapon set (2026-12-23)? | "Show the lower DPS" | §1.1: "Stops" only when no weapon set can use the skill. Replaces §10 rows 5 and 12: Titan's bow is Worse, Likely, -45% DPS, because his spare mace is in set 2 |

No open question. Case 9 of §7 (a rare against a worn guide pick) is our reading of "should override"; it is one row to switch.
