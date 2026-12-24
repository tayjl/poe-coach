# Easier to start, easier to follow, safer to trust

Agreed with the owner on 2026-12-23. The flow to reach: **download the app, pick a guide, add your gear once (or paste a
PoB code), go.** Nobody has to install Path of Building.

The rule behind every step: the app works things out itself, asks one easy question when it can't, and never guesses
silently.

## Decided by the owner

- Order: start, then testers, then daily use, then trust, then the public release. Endgame and the website come later.
- Running PoB headless is fine. Installing PoB only to export one code is not.
- A button adds a downloaded guide zip to the game's BuildPlanner folder.
- Players enter their gems once in setup, then update them when they socket one.
- The app may ask short questions in town: one at a time, never in a fight, and they can be turned off.
- Microsoft Store: check whether the app can go there, before the public release and after the testers.
- The owner knows 3 to 5 PoE2 players who will try it. That finds problems; it doesn't prove accuracy, so there are still no
  public accuracy claims ([decision-engine-plan.md](decision-engine-plan.md) §8.2 asks for at least 20 players).

Decided by the agent, open to a no:

- When gems or passives come from the guide, the card still answers, never surer than `Likely`, and says what was assumed.

## Steps

| Step | What | Done when |
|---|---|---|
| **S1** Guide zip | Find guide zips in Downloads, show title and stage count, add on a click or by dropping the file on the window. Only `.build` files are copied. A newer version of the same guide asks first, keeps the player's stage, and the old files are kept in the app's folder | A real Mobalytics zip becomes the followed guide in two clicks; nothing is overwritten without a yes |
| **S2** Small engine download | Fetch only the parts of the PoB release the app uses, each checked against a pinned hash; the full zip stays as the way back | A fresh install passes the `pob` tests; size measured, not estimated |
| **S3** Character without PoB | Level and act from the log, worn gear by Ctrl+C, gems from the player (the guide's as a start), passives from the log with gaps from the guide, attribute split from three numbers on the character panel | On every full test build, cut down to what the app would know, no answer is Better where the full build says Worse, or the reverse |
| **S4** Setup screens | Who are you playing, which guide, download the calculator, gems and gear. Layout C of [the mock](setup/mock-1.html), chosen by the owner on 2026-12-23: no setup screen, the Character page asks for one thing at a time. Also spots exclusive fullscreen, a game that isn't in English, and Steam in an unusual place | The first next step shows before the download ends; at most three questions before it |
| **S5** Testers | "Report a wrong answer" saves a file without names, which the player sends. Installer checked on a clean PC | 3 to 5 players set it up without help |
| **S6** Stays right while you play | "Did you put on X?" in town; **Done** on a gem step updates the character, with Undo; "You have 4 of 6 Endgame uniques. Switch?" in app and overlay; level, price, trade link and known boss on a unique's step; reward reminder on entering its zone; a passive order for guides without one; the weakest slot | One test per question; none asked outside town |
| **S7** Trust | Say what was assumed; the character panel check in setup; bonuses that count as 0% are named; no bonus named that the main skill can't use; the 3% limit made the same in both directions; every "Can't tell" has a button for its fix | Known limits in [STATUS.md](../STATUS.md) shrink; the expected failure in the benchmark passes |
| **S8** Public release | Offers new app versions, above all after a game patch; signing or the Store | A clean PC installs it without a scare |

After that: the whole guide on one line ("2 gems, 3 items, 12 passives" between stages), endgame, own tips on steps,
shareable guide files, the website.

## Facts behind it (checked 2026-12-23)

- Three guide zips on the owner's PC hold 6 or 7 `.build` files each, no subfolders, none over 11 kB.
- The engine was a 402 MiB download, of which 88 MiB stayed on disk. Since S2 (built 2026-12-23) it is 5.3 MiB and 38 MiB:
  the app fetches only the files it reads, each checked against a pinned hash.
- `calc/compose.py` can already write a build without a PoB save, from level, tree, gems and gear. `services.py` never gives
  it a tree or gems, so without a PoB build every check ends in "Can't tell". It writes gem quality as 0.
- One early test (Jane, [07-independence-spikes.md](../research/07-independence-spikes.md) S1) matched PoB on life, energy
  shield, EHP and DPS from such a build. One character is not proof.
- Ctrl+C on a skill gem gives level and sockets. A socketed support copies its skill instead, so supports are picked from a
  list. Never ask the player to unsocket.
- No line for gem changes is known in Client.txt. Zone names are in it, and `data/quests.json` has the zone of each reward.
- 51 lines in PoB's unique data name a drop source, some of them "No longer obtainable".
- Microsoft says Store apps get no SmartScreen warning. SignPath signs open-source projects for free, but the warning can stay
  for a while, and it allows no proprietary parts; our data files come from the game.

## S3: what an experiment showed (2026-12-23)

The three full test builds were cut down to what the app would know without PoB, and 164 items were judged on each, against
the full save. This is a throwaway experiment on three builds, not a claim about accuracy.

| What the app knows | Jane (Lich, 50) | Titan (96) | Minions (100) |
|---|---|---|---|
| Everything but jewels, settings and gem quality | 164 the same | 154 the same, 1 swap (see below) | 161 the same |
| + attribute choices unknown | 139: 24 say "Not yet" wrongly | 154 | 161 |
| + weapon sets unknown, gem levels guessed | 153 | 154 | 161 |
| + 15% of the passives missing at random | 102, **3 swaps of Better and Worse** | 154, 1 swap | 160 |

What follows for the build:

1. **Gem levels and supports matter little** for "better or worse?" here: all changes came from attributes and passives.
2. **Attributes:** a guessed split must never give "Not yet". The gear a character wears proves a minimum of each attribute, so
   the guess starts there. Three numbers from the character panel settle it.
3. **Passives:** a log that started late is the real danger. Work the item out twice, with only the logged passives and with the
   gaps filled from the guide. If the two disagree on better or worse, the card says so and asks for the tree; it never picks one.
4. **The Titan's swap comes from the test build, not from the app.** Its save lists Giant's Blood without the passives that lead
   there, so PoB doesn't count it and the shield beside the two-hander is only kept because the save shows it. With the
   missing seven passives added, the bare build keeps the shield too.
5. **Only Jane says anything about passives.** PoB counts 42 of the Titan's 129 passives and 17 of the minion build's 132, because the
   old trees were converted. Before S3 is called done it needs two or three real builds with whole trees.

### As built (2026-12-23)

The rules a character without a PoB build is judged by (`core/ownbuild.py`, `Services.check_item`):

- **Worn gear comes first.** No answer until the eight armour and jewellery slots and the hands of the main skill's weapon set are
  copied or marked "Nothing there". A review showed why: with four items missing, a Worse ring read as Better (EHP +17%
  instead of -12%). "Skip" only means "not now". A two-hander other than a bow leaves nothing to ask for the off hand.
- **The way to a logged passive must be there.** A late log lacks the first passives, and PoB drops all that hangs on them. The
  app adds the way, along the guide where it can. Before that, one of 12 late logs on two real guides swapped Better and
  Worse; after it, none did.
- **Two calculations on a late log,** with and without the guide's passives. If Better and Worse swap, in the best slot or in the
  one chosen, there is no answer. Nor is there when more than a seventh of the points (at least 5) can't be placed.
- **Changes right after a restart.** The log names nobody until the next level, death or own chat line. Passives changed before
  that count for the character named next, if they refund what it has. Otherwise, and for every other character they could be of,
  they stay a doubt the card names until the log shows those passives again. A simulation
  with a lost respec gave 15 swaps in 1,080 answers; with the changes kept, none in 3,240 (10 changed versions of Jane's tree:
  a respec before and after the game names her, and six passives taken).
- **A remade character** starts with nothing known: gear, gems, attributes and empty slots of the old one wait for the answer to
  "is this a new character?".
- **Attributes:** a guess blocks an item only when no other choice could cover the shortfall (5 per Attribute passive). What the
  player's three numbers told is forgotten when an Attribute passive is refunded.
- **Never `Sure`,** and the card names what was assumed: passives, attributes, gems, the other weapon set, jewels.
- The player's gems, attributes and empty slots are kept per character (`own_facts`). A gem without a level is as high as the
  character can use, so it follows level-ups. One copied gem takes its place among the guide's; only the player's yes to the
  whole list ends the note about gems.

Measured on Jane, the only PoB save with a whole tree, against her full save on the 25 test items: no swaps of Better and
Worse. The same answer on at least 21 with a full log, 20 without the last 15% of the passives, 19 without the first 30%, and 16 with
half the log or none. The two real guides (a Duelist and an Infernalist, four stages, borrowed gear) were compared with
their own full log, not with a PoB save, so they show that a late log is safe, not that the numbers match PoB.

## S4: as built (2026-12-23)

`core/setup.py` says what to ask, `ui/setup.py` has the bar and the gems, `CharacterView._sync_setup` puts them on the page.

- **One question at a time,** in a bar along the bottom of the Character page: who, guide, gear, gems, calculator, attributes.
  The gems take the place of the stats until setup is over. Each question but the first can wait ("Later"). "Paste a PoB
  code" ends most of it at once. With a PoB build nothing opens by itself.
- **The first next step shows after two answers,** who and guide, also while the calculator is still loading. Its download starts
  after the first answer, never at app start, and by itself only once, also over restarts: after Cancel, "Later" or a failure
  there is a button.
- **Gear:** the ten main slots in any order. A copy goes in the first slot that nobody has said anything about and never replaces
  a known item. A second copy of the same ring asks "I wear two of these". Flasks and charms aren't asked: no answer rests
  on them.
- **A copy counts as worn only while the overlay says so.** It opens by itself with what is left to copy, also when the app's page
  is hidden. Closed by the player, or with the game in exclusive fullscreen, copies are checked as loot again and the bar
  says how to go on. Otherwise loot could become worn gear unseen. A closed list stays closed.
- **Nothing goes over to another character:** unsaved ticks, a copied ring and typed numbers are dropped on a switch and on a
  remake.
- **Gems** start as the guide's. Untick what isn't there, change a level, add a skill or a support by name. A level that isn't touched
  follows the character. "Gems" in the toolbar opens them again at any time.
- **Attributes** are asked last, once all gear is known and the numbers are in. Three that don't fit the gear are refused. If the
  numbers fail, the bar says why and offers "Try again".
- **Setup never comes back by itself.** What opens up later (another Attribute passive, a cleared slot) shows as "Finish setup" or
  "Attributes" in the toolbar. A character made again starts over.
- **With gear and gems told, the guide compares:** "Add X" for what is missing, as with a PoB build. Before that it only names
  what it lists. Weapon set 2, flasks and charms stay "not checked", as nobody asked for them.
- Also: a game in exclusive fullscreen is said, an item in another language says so, and the game's log is found through Steam's own
  setting or beside the running game.

## S5: as built (2026-12-23)

- **"Wrong?" beside the answer on the Loot page.** The player says what it should be, and why if they like. The file goes to
  Downloads and on the clipboard, so Ctrl+V in a chat sends it. The app itself sends nothing.
- **The file holds what the answer was worked out from** (`core/report.py`): the item, `decide`'s inputs with PoB's numbers, the
  answer, and the build as a PoB code, marked with the main skill that was used; for a late log also the build without the
  guide's passives. The last 50 answers keep this in memory. The answer in the file is always the one that was on screen: if the
  facts behind it are gone (a restart, or the item was judged again with other gear), it says so and has the build as it is now.
- **Without names:** only the parts PoB computes from are kept: no notes (also none on slots and gems), titles, item links or
  import data, and no item ids of the game's account. The character's name is taken out of the app's sentences. Party buffs are
  left out too, and the file says when there were any. Custom modifiers and a tester's own note go in as typed.
- **The clipboard gets only the file,** through Windows itself: Qt would add its path as text, with the Windows user name in it.
- `tests/core/test_report.py` works the answer out again from the file alone (`replay`), and PoB gives the same numbers for the
  build in it. A tester's report can become a test that way.
- **Clean PC:** the downloads would have failed on a new Windows, whose certificate list is nearly empty; Windows checks them
  now. User names with a space and non-English letters work. `packaging/check_installer.ps1` installs, updates and removes
  the app in the release build.
- What testers get to read: [testers.md](../testers.md).

## S6: as built (2026-12-24)

- **One question at a time, only in a town or hideout** (`core/questions.py`): on top of the overlay and in the bar on the
  Character page. Never while setup asks, on another character, or while looking at another stage. "Town questions" in
  Settings, Game turns them off.
- **"Did you put on X?"** is about the newest item of the last 24 hours that was Better, or that the guide wants now, and that isn't
  worn as far as the app knows. It names the item it goes in place of. Yes puts it on; No is final for that check.
- **"Switch to Endgame?"** comes once half of the uniques the next stage adds are worn or were copied ("You have found 4 of its 6
  uniques"), only for a stage the player can only choose by hand. After "Not yet" it waits for one more unique.
- **Done on a gem step** (overlay and Skills page) puts the gem in the build, so numbers and answers count it. With a PoB build it is
  kept beside that one save, for that one character (`gem_edits`); PoB's file is never written, and a newer save replaces it. Undo
  takes them back one by one. Without a PoB build it changes the player's own gems, and Undo is there until they change again. The game's log has no line for gems, so nothing here happens by itself.
- **Rewards:** entering a zone with a permanent reward shows it with "Got it". Which of several was picked is still set on the Progress
  page. Points are often granted in town, so the log can't tell.
- **Uniques:** the step, the slot's pop-up and the Uniques list say the level, the price and the boss, as far as known, and
  "Trade" opens the trade site in the browser. PoB names a boss for 41 uniques and calls 10 no longer obtainable.
- **Passives:** where a guide gives no order, the next three picks are those that add most DPS and EHP per point, on routes through the
  guide's own passives ("Best first" on the Tree page). A guide with levels keeps its order. Not while passives are assumed. One PoB
  can't weigh (it stops the main skill, say) comes after the others.
- **The weakest slot** is the worn rare, magic or plain item where a rare on the same base (its implicits, runes and quality kept) with
  the three stats that do most here would add most. One line of advice. Uniques are left out: PoB doesn't count all they do. About 1 second of PoB on a quiet PC, so it is
  worked out only in a town or hideout, once per change of gear or build.

## S7: as built (2026-12-24)

- **Every "Can't tell" that has a fix has a button for it** (`FIXES` in `ui/answerview.py`): finish setup, copy your gear, import
  the build, install PoB, pick a skill, check the game log, or try again. The line beside it says why. Where the item itself is the
  reason (it needs a bow, say) there is no button. A missing hand of another weapon set is asked for by itself, as setup only knows
  set 1. On the Loot page such an item says why and has "Check again".
- **Setup ends with "Does the game show these?"**: the app's life, energy shield and four resistances. "Yes" keeps them as checked
  against the game, "No" opens "Compare with game" with the app's numbers filled in, so only the different ones need typing. It is
  asked once the attributes are settled, as guessed ones make life differ, and only when there are numbers to show. A setup finished in an older version isn't reopened for it.
- **What was assumed is one line:** "Guessed: gems, 14 passives, 22 attribute picks", and "Left out: 3 passives, jewels" once pinned.
- **Resistances below zero** can be compared now; before, "Compare with game" refused them.
- **The 3% limit is the same step both ways,** so a loss of about 2.9% counts as much as a gain of 3%.
- **Lines PoB never counts are named** ("PoB doesn't count: ..."), from a short list made by hand for v0.26.0.
- **"Only counts on ..." is dropped when it changes no number** for this character. It may show for a moment, until the second
  check ends.

## What stays weak

- Guides and trading open in the browser: the sites' terms rule out fetching, and trade search was dropped (2026-12-23).
- Until gems and passives are confirmed, damage is an estimate.
- Importing from the account isn't possible: GGG's registration is closed, and using PoB's login would be impersonation.
