# Auction: progress

Build order from `docs/auction_spec.md`, with what was built and how it was checked.

## Decisions taken

| Open decision | Choice |
|---|---|
| Hosting | Part of the main site: one FastAPI server (`web/server.py`) mounts the auction under `/auction`, on a free Hugging Face Space (Docker) with Neon for Postgres. Files: `Dockerfile`, `deploy/`, `.github/workflows/deploy-space.yml`. Fly.io was dropped: it is no longer free. |
| Identity | Guest names with a device token in the browser. Rejoining on the same device restores your franchise. |
| Pools | Both: next season (everyone from the last three IPL seasons) and Legends (every IPL player at their peak). |
| Auction defaults | IPL numbers: ₹120 cr purse (mega auction), squads of 18 to 25, 8 overseas in a squad and 4 in an XI, base prices ₹30 lakh to ₹2 cr, IPL bid steps. Right-to-match cards in mega auctions; the ₹18 cr overseas pay cap in mini auctions. |

## Checklist

1. Game server, rooms, lobby, guest identity, reconnection: done.
2. Player pool, nationality, roles, simulated value, base prices: done.
3. Live auction with rules, timer, pause, sets, unsold and accelerated rounds, right to match: done.
4. AI managers (casual, standard, sharp): done.
5. Squads, lineups, captains, hidden submission in a timed window before every match: done.
6. Fixtures, instant and live matches, standings, playoffs, records, awards: done.
7. Managed matches, helpers, chat, exports, archive: done.
8. Hosting files, Lab navbar link, docs: done. Going live needs a Hugging Face account and a Neon database in your name (see the README, Deploying).

## Validation

| Check | Result | Where |
|---|---|---|
| Auction rules, bid steps, purse reserve, overseas and domestic places | unit tests pass | `tests/test_auction.py` |
| Simultaneous bids, retried bids, pause, invariants after every sale | unit tests pass; ten people bidding at once for 90 s: 24,630 bids sent, replies in 7.8 ms (median) and 9.9 ms (95th percentile) on a 4-core machine, no double sales, purses add up | `tests/test_auction.py`, `tests/load_auction.py` |
| Fixtures: every pair, home and away balance, no self matches, one match a round | property tests for 2 to 10 sides pass | `tests/test_auction.py` |
| A league match equals the engine's own simulation ball for ball; managed changes leave earlier overs unchanged | test passes | `tests/test_auction.py` |
| Whole room end to end: lobby, auction, lineup windows, season, awards, exports, reconnection | passes against a live server in instant and managed modes (325 decisions between overs accepted in one season) | `tests/e2e_auction.py` |
| Home advantage beyond the ground and the players | none: home sides won 50.0% against 49.4% predicted, interval includes zero, so none is added | `home_advantage.py`, `artifacts/evaluation/home_advantage.json` |
| Does simulated value rank players like the next season? | weakly, like simple records: Spearman 0.06 to 0.09 on 2026 against 0.03 to 0.13 (previous season) and 0.10 to 0.17 (last three seasons); a season agrees with itself at only 0.10, so the test cannot separate them | `value_check.py`, `artifacts/evaluation/value_check.json` |
