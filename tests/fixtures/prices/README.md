# Price fixtures

Real answers from the public poe2scout API (https://api.poe2scout.com), fetched on 2026-12-23 and
trimmed to a few items. Icon links and item metadata are removed, and `Total` matches what is left.
League: Conquerors of Wraeclast.

| File | Request |
|---|---|
| `scout_leagues.json` | `/poe2/Leagues` |
| `scout_currency.json` | `Currencies/ByCategory?category=currency&frequencyHours=1&referenceCurrency=exalted` |
| `scout_uncutgems.json` | `Currencies/ByCategory?category=uncutgems&frequencyHours=1&referenceCurrency=exalted` |
| `scout_uniques_accessory.json` | `Uniques/ByCategory?category=accessory` |

The trade site answers in `tests/pricing/test_trade_optin.py` are synthetic: that API was never called.
