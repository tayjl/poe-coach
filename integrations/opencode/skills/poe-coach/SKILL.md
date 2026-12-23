---
name: poe-coach
description: Use for questions about the user's own Path of Exile 2 character - is this item better or worse, what am I wearing, what are my resistances or DPS, what should I do or look for next. Reads their poe-coach app through the `poecoach` command.
---

# poe-coach

poe-coach knows the player's character, worn gear, build and guide. Its numbers come from Path of
Building (PoB). Run a command below, read the JSON, and answer from it.

## Commands

Always pass `--json`. Each command prints one JSON object with a `schema` key (`poecoach/<version>`).
`null` means not known, never 0.

Exit codes: `0` ok. `1` no data: the JSON still prints and says what is missing. `2` wrong use. `3`
the database is busy: try once more. `4` and `5` the database can't be used: show the player the
message.

### Who and where

```sh
poecoach status --json
```

- `character`: the one the player chose in the app. `null`: none yet, and only they can choose it, in the app.
- `class`, `level`, `act`, `zone`: from the game's log.
- `stage_label`: the guide stage they are at.
- `log_found`: false means poe-coach can't see the game's log, so level and zone may be old.

### Is this item better?

Save the whole item text (Ctrl+C on the item in the game) to a UTF-8 file, line breaks included:

```sh
poecoach item --json item.txt
```

If the player has just copied the item, leave the file out and the clipboard is read:

```sh
poecoach item --json
```

`status` says what happened:

| `status` | Meaning |
|---|---|
| `verdict` | Judged: read `verdict`. `lines` may add that the guide has no stage for their level |
| `worn` | They already wear it, in `worn_slot`. `worn_conflict` true: the same item with other stats |
| `not_gear` | An item, but not one you wear |
| `unreadable`, `not_item` | Ask them to copy the item again |

In `verdict`, **`answer` is the thing to read**:

- `outcome`: `better`, `worse`, `same`, `trade_off`, `not_yet` (they can't use it yet; `then` is the
  answer once they can) or `cant_tell`. It is always about their build.
- `certainty`: `sure` or `likely`. Say "sure" only when `checks_done` is also true. `null` for `cant_tell`.
- `lead`: `build` normally. `guide_pick`: the guide wants this unique, so say that first.
  `guide_keep`: they wear the guide's pick, so keeping it comes first.
- `findings`: the reasons, most important first. The first one is the main reason. Each has a `code`, a
  `subject`, and `before`, `after` and `need` where they apply.
- `slot`: where it was compared. `replaces_guide`: the guide item it would push out.

A finding's `role` says how to use it: `refuse` is why there is no answer, `gate` is what stops them
using it, `weighed` is a percent change that decided the answer, `note` is worth a mention. The code
`unchecked` names something that was not checked: pass that on.

Next to `answer`: `dps_pct` and `ehp_pct` are the changes in percent, `main_skill` is the skill the DPS
is about, `compared_to` is the item worn now, and `reason` and `warnings` are ready-made sentences.
`method` is `pob` when the numbers are PoB's. If it is `rough`, there is no PoB number: **say "Can't
tell" if it is better**, and give `reason`. (A `guide_pick` lead or a `not_yet` still stands: they need no
number.) If `answer` is `null`, something changed during the check: run it once more, and if it is still
`null`, say "Can't tell". `kind` is the older, coarser word for the answer: read `answer`, and never pass
`kind` on as a verdict of its own.

### What does my guide want now?

```sh
poecoach guide next --json
```

- `stage`, `next_stage`: this stage and the one after. `stage` is `null` when no stage fits.
- `actions`: one per slot. `text` is the slot, then the stats to look for, best first.

This is the guide alone. It does not look at what they wear.

### What am I wearing?

```sh
poecoach gear --json
```

`slots` has one entry per slot: `label`, `name`, `base`, `rarity`, `item_text` (the full item), `at`
(when it was read), `mods_hit` and `mods_missing` (the guide's top stats it has and lacks). `source`
`unknown` means the slot has not been read, not that it is empty.

### What are my numbers?

```sh
poecoach stats --json
```

`stats` is `null` when there are none, and `error` says why. Otherwise: `life`, `es`, `mana`, `spirit`,
`ehp` (effective hit pool), `dps` (its unit is `dps_label`), `res` (resistances now), `res_missing`
(points under the cap), `str`, `dex`, `int`, `req` (attributes the build needs), `max_hit` (biggest hit
survived, by damage type). `snapshot` says which build this is and when it was read.

### What should I fix next?

```sh
poecoach steps --json
```

- `steps`: up to three, most important first. `count` and `label` read together ("2 quest rewards");
  `tooltip` has the detail.
- `skills.changes`: gems the guide wants. `kind` is `add_skill`, `add_support` or `upgrade_support`
  (`gem` instead of `replaces`). `from_level`: not before that level. `stage` set: for the next stage.
  `skills.missing` says what is not there to compare with.
- `tree.next`: passives to take, in order: `target`, its cost in `points`, and `now` true when they can
  pay for it. `tree.left`: points to spend. `left_reason` and `next_reason` say why one is empty.
- `error` set: no PoB numbers, so resistances and attributes were **not checked**. Say so.

## How to talk about it

- Take every number from the output. Never work out, round up or guess one, and never fill a gap from
  what you know about the game.
- No PoB number means "Can't tell", plus the reason and the one thing that would fix it.
- Never sound surer than the output. `likely` is "likely better", not "better".
- Lead with the answer, then the main reason in one line. Details only if they ask.
- General game knowledge is fine when you say that is what it is, apart from poe-coach's answer.
- You can't change anything in poe-coach. Choosing a character, a build or a guide is done in the app.
