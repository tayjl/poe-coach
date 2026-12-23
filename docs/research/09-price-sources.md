# poe-coach research 09: price sources

Checked on 2026-12-23. "Live" means a real request was sent that day, with a generic User-Agent, no cookie and no login. The code is in `src/poecoach/pricing/`.

## Decision

| Source | Used? | Why |
|---|---|---|
| poe2scout | **Yes, the only bulk source** | Public API, and its README invites use |
| poe.ninja | **No** | Its docs ask desktop apps not to call it directly |
| GGG currency exchange feed | **No, for now** | Works, but adds little and one GGG rule is unclear |
| Trade site link | **Yes** | Only a link; the browser opens it |
| Trade site API (opt-in, D1) | **Built, off by default, never run live** | Undocumented by GGG |

## poe2scout (used)

- Rules: the [README](https://github.com/poe2scout/poe2scout) says "The public API is available at api.poe2scout.com/swagger" and "Please include a `User-Agent` with contact information if you are making sustained use of the API." No rate limit is published and no limit headers were sent. It doesn't ask for credit.
- Spec, live: `https://api.poe2scout.com/openapi/v1.json`.
- **Leagues**, live: `GET /poe2/Leagues` gives `[{Value, ShortName, IsCurrent, DivinePrice, BaseCurrencyApiId, ...}]`. Two leagues had `IsCurrent: true`: "Conquerors of Wraeclast" and "HC Conquerors of Wraeclast". We take the one without "HC ".
- **Prices**, live: `GET /poe2/Leagues/{league}/Currencies/ByCategory` and `.../Uniques/ByCategory`, with `category`, `page`, `perPage` (at most 250), `dataPoints` (7 or 8), `frequencyHours` and `referenceCurrency=exalted`. The answer is `{CurrentPage, Pages, Total, Items: [{Text, Name, CurrentPrice, CurrentQuantity, PriceLogs: [{Price, Time, Quantity} or null]}]}`.
- **Categories**, live, from `/Items/Categories`: 17 for currency and 7 for uniques. They are a fixed list in `scout.py`, so a new league mechanic needs an app update. Waystones are not in it.
- Wrong league, live: HTTP 400 `"Invalid league."`.
- Caching, live: no ETag. It sends `Last-Modified`, and `If-Modified-Since` gave a real 304.
- `/Items` returns every price in one request (79 KB) but without listing counts or dates, so it can't support a confidence level.

What the numbers mean (read in the project's source, `UniquePriceLogWorker.cs`):

- **Unique = the cheapest instant-buyout listing**, not a median. Corrupted copies are left out, except for jewels. The count is the number of listings. All 96 accessories had a price dated 21 or 22 December, so expect uniques to be up to about two days old.
- **Currency = the last full hour on the currency exchange.** The count is units traded in that hour.

So for a unique the honest wording is "from ~3 ex", not "~3 ex".

## poe.ninja (left out)

[Its API docs](https://poe.ninja/docs/api) allow third parties to use the economy endpoints, but say: "Desktop apps and other clients should proxy these requests through their own backend rather than calling the endpoints directly from end-user machines." poe-coach has no backend, so direct calls go against that. No request was sent to its API.

To add it later, either run a small backend or get poe.ninja's permission.

## GGG currency exchange feed (left out for now)

- Documented as "Public API", with no login: `GET https://web.poecdn.com/api/currency-exchange/poe2/<hour>` ([reference](https://www.pathofexile.com/developer/docs/reference)).
- Live: HTTP 200, 190 KB compressed, `{next_change_id, markets: [{league, market_id, market_pair, volume_traded, lowest_stock, highest_stock, lowest_ratio, highest_ratio}]}`, 4,033 markets for one hour across all leagues.
- It covers currency only, and poe2scout already gives hourly currency prices.
- Items are ids such as `Metadata/Items/Currency/CurrencyRerollRare`, so it needs a name table we don't have.
- GGG's policy says desktop apps "must use a public OAuth client if interacting with our APIs", and registration is closed. Whether that covers this public feed is unclear.

It is the best second source if poe2scout goes away.

## Trade site link (used)

- Format: `https://www.pathofexile.com/trade2/search/poe2/<league>?q=<search as JSON>`. This is what Exiled Exchange 2 opens from its own Browser button (`TradeListing.vue`, `makeTradeLink`, read 2026-12-23). Category ids come from the same project.
- **Not confirmed: that the page opens without a login.** One plain request got a Cloudflare 403, so no more were sent. It has to be checked once by clicking the link in a normal browser.
- Rares are searched by category and up to three of their best mods, at 90% of the roll. Uniques are searched by name.

## Trade site API (opt-in, never run live)

- Written from the request and answer shapes in Exiled Exchange 2 (`pathofexile-trade.ts`) and poe2scout (`PoeTradeClient.cs`), both MIT: `POST /api/trade2/search/poe2/{league}`, then `GET /api/trade2/fetch/{ids}?query={id}&realm=poe2`. The test answers are synthetic.
- The rate-limit headers follow [GGG's documentation](https://www.pathofexile.com/developer/docs#ratelimits).
- **Risk to weigh before showing the setting:** GGG's docs say it is against the Terms of Use (7i) "to reverse-engineer endpoints outside of this documentation". Also, the trade page refused our plain request with a 403. The API may do the same, and then the feature switches itself off on the first click.

## Rare tier

No price source covers rares, so `rare.py` only looks at the rolls. A roll is "strong" when it reaches the second-best tier for that mod on that kind of item. Those values were generated from PoB2 v0.26.0 `Data/ModItem.lua`. Three strong mods give "Likely valuable", and boots also need strong movement speed. The rule has not been checked against real sales, so its confidence is never high.

## Limits of the existing tables

No migration was needed, with two compromises:

- `http_cache.etag` also holds a `Last-Modified` date, because poe2scout sends no ETag.
- `prices.fetched_at` holds the time the source says the price is from. The time we asked is in `http_cache.fetched_at`.

`prices` has one value per item, so a bulk `PriceBand` has `low == median`.
