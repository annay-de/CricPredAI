# CricpredAI Auction: build prompt

Built in `auction/`. The decisions below were settled as recorded in
`docs/auction_progress.md`; this file is kept as the original brief.

Paste this into Claude Code in the CricpredAI repository.

Build a multiplayer auction-to-tournament mode inside CricpredAI, in the
spirit of playauctiongame.com (take ideas from its public experience only; no
copying of its code, branding or assets). A host creates a room. Each
participant first chooses a franchise name and home ground. They then bid
for real IPL players in a live auction the host controls (start, pause,
resume, skip, re-run unsold). After the auction, each franchise picks XIs
from the players it owns and plays the others in a league or round robin
with playoffs, as the host chooses. The fixtures use the franchises' own
names and home grounds. Every match is simulated ball by ball by the same
tested engine as the Lab. The season ends with a champion and IPL-style
awards.

Read the repository first (README, `engine.py`, `app.py`, `theme.py`,
`bowling_model.py`, `legends.py`, `artifacts/`), reuse what is there, keep a
progress checklist in `docs/auction_progress.md`, and follow the rules below.
Ask before choosing hosting or adding paid services.

## Ground rules (carried over from the rest of CricpredAI)

1. **Data or nothing.** Every effect on a match comes from the tested engine:
   players, ground, captain, era. No hand-set boosts, no "aggression"
   sliders, no invented home advantage. A setting that cannot be learned
   from data and checked on unseen seasons is not offered.
2. **IPL players only.** The pool is the 806 players in the IPL data.
3. **Reuse, don't fork.** `engine.py`, the artifacts, the bowling-change
   model, Legends profiles and the replay component are used as they are.
4. **Same look.** Palette, type and components follow `theme.py`.
5. **Plain words.** Minimal copy, sentence case, nothing bold.

## What decides a match (and so what managers control)

| Manager decision | Effect in the engine | Basis |
|---|---|---|
| Who you buy | The players' learned skill | Outcome model trained on every IPL ball |
| Playing XI and batting order | Who faces and bowls, in what order | Engine |
| Captain | Who bowls when (captain's own habits) | Bowling-change model, captain habits tested on 2026 |
| Bowling options and per-over plan | Over-by-over overrides | Engine |
| Impact Player | Substitution at the break or for the whole match | Engine |
| Home ground | The ground's measured scoring pattern | Ground effect, capped at the strength tested on 2026 |
| Toss call | Bat or bowl first | Toss is a model input |

Not offered, because none were supported by data: batting intent, pitch,
dew, boundary size, form dials, weather. Home advantage is offered only if a
test shows a real effect beyond the ground (see Validation).

## Architecture

Streamlit reruns a script per browser session. It cannot hold authoritative
shared state or push live updates to other people, so the auction cannot
live inside the current app.

- **Game server**: FastAPI with WebSockets, in this repo (`auction/`), importing
  `engine.py` and the artifacts directly. It owns all state: rooms, purses,
  bids, squads, fixtures and results.
- **Database**: Postgres for rooms, franchises, squads, matches and the event
  log. Each room's live auction is a single in-process actor (one task per
  room), so bids are serialised without Redis. Redis is only needed if the
  server ever runs on more than one machine.
- **Client**: a small React app served by the game server, styled with the
  CricpredAI tokens. The Streamlit site gets an "Auction" entry in the navbar
  that links to it. The two share artifacts, not sessions.
- **Hosting**: Streamlit Community Cloud cannot run the game server.
  Options: Fly.io, Render or Railway (server) with Neon or Supabase (Postgres).
  Free tiers are enough for friends' games.

## Rooms and lobby

- Create a room (private by default): name, 6-letter join code, invite link,
  optional password, maximum franchises (2 to 10), spectators on or off.
- Guest identity: a display name and a device token kept in the browser;
  refreshing or reconnecting restores your franchise.
- Lobby shows participants, ready state and connection state.
- AI franchises can fill empty slots (host's choice).

## Host controls

Before the auction: settings, kick, lock room, add or remove AI franchises,
transfer host. During the auction: start, pause, resume, skip a player,
re-run unsold players, accelerated round, end auction (only when every squad
is legal). During the season: generate fixtures, run, pause, set lineup
deadlines.

Once bidding starts, rules, purses and results are frozen. Any correction is
shown to everyone and kept in a permanent event log. The host plays as a
normal franchise with no competitive advantage.

## Franchises

- An existing IPL identity or a custom one: name, short name, two colours
  from a palette, an emblem chosen from a set of shapes, home ground.
- Home ground from the grounds in the data (at least three matches).
  The host decides whether two franchises may share a ground.
- Locked when bidding starts.

## Auction settings (IPL defaults)

| Setting | Default |
|---|---|
| Type | Mega auction |
| Player pool | Next season (latest data), or Legends (everyone at their peak) |
| Purse | 120 crore (stored as integer lakhs) |
| Squad size | 18 to 25 |
| Overseas | 8 in the squad, 4 in an XI |
| Increments | 5 lakh to 1 cr, 10 lakh to 2 cr, 20 lakh to 5 cr, 25 lakh above |
| Timer | 15 s, reset to 10 s on a bid |
| Order | Sets by role and tier, players shuffled within a set |
| Unsold | One accelerated round at the end |

Retention, right to match and trades are off at first and can come later.

The server checks before starting that the pool can fill every squad legally.

## Player pool and profiles

- Every IPL player in the data, with an ID, role (batter, wicketkeeper,
  all-rounder, pace, spin, measured from what they actually did), batting
  hand, bowling type, teams played for, and their records: overall, by phase,
  by ground.
- **Overseas status**: needs nationality. Source: Wikidata (country for
  sport), matched through the ESPNcricinfo IDs we already use. Players
  without a recorded nationality are flagged, not guessed.
- **Base price**: tiers from the player's simulated value (below), so it
  comes from the model rather than a guess. Real past auction prices can be
  shown as history if a public dataset is added; they are not used in
  matches.
- **Photos**: none (licensing). Monogram tiles in team colours instead.
- Missing data is shown as missing ("fewer than 100 balls"), never filled in.
- **Historical pools are out**: an honest 2015 auction would need models
  trained only up to 2015 for every season. The Legends pool covers
  cross-era fun.

## Value: what a player is worth

**Simulated value**: put the player into a standard average XI in place of
a replacement-level player in the same role, simulate a block of matches at
neutral grounds, and measure the change in win probability. That gives
wins added per match, a defensible and transparent number, labelled as a
model estimate. It drives base-price tiers, the optional "value" column, and
the AI managers. It is never presented as a market price.

## Live auction

Screen: current player (profile, records, simulated value if enabled), base
price, current bid and bidder, next valid bid, countdown, every franchise's
purse, squad size and overseas count, bid history, sold and unsold lists,
upcoming sets.

Server rules for every bid: room member, current player, auction running,
correct increment, enough purse to still complete a minimum squad at base
prices, squad and overseas room, timer still open. Bids carry a client ID
so a retried bid is not counted twice. The room actor processes bids one at
a time and stamps each event with a sequence number. The sale (purse, squad,
player status) is one database transaction. Pausing freezes the clock and
rejects bids. Reconnecting clients receive the full current state. The
auction keeps running if the host drops.

## Helpers (host can switch off)

Private watchlist, side-by-side comparison, purse planner, role coverage,
batting and bowling depth, overseas slots left, remaining pool by role.
Simulated value, if enabled. Nothing private is visible to opponents.

## AI managers

They play under the same rules with the same information as a human, plus
the simulated value. Each AI franchise has a target squad shape and bids up to
`value x need x purse pressure`, where need rises when a role is short and
purse pressure falls as money runs out. Difficulty sets how close it bids to
value and how well it plans the purse:

- Casual: bids on name and role, makes mistakes.
- Standard: follows value and need.
- Sharp: also plans for players still to come.

In the season they pick their XI with the Lab's optimiser and use the
learned captain model for bowling. No LLM calls.

## Squad management

A dashboard for each franchise: squad with prices, purse left, role and
overseas mix, depth chart, fixtures, results, player stats.

Before each match: XI (legal and only your own players), batting order,
captain, bowling options, optional per-over plan, Impact Player. Saved
lineups, including ones for particular grounds. An automatic pick using the
optimiser. Lineups are checked by the server and hidden from the opponent
until both are locked.

## Season

- Formats: single round robin, double round robin (home and away), IPL-style
  (groups, 14 league matches each), custom.
- Fixtures use the franchises' home grounds, with balanced home and away and
  no repeats. Impossible settings are explained, not patched over.
- Points: 2 for a win, 1 for a no result. Ties go to a super over. Net run
  rate as the tie-break.
- Playoffs: top four with qualifier, eliminator, qualifier 2, final; or top
  two final.
- A full calendar is shown before the start.

## Match modes

- **Instant**: one simulated match. Scorecard, result, worm, Manhattan,
  win-probability chart.
- **Watch live**: the same match revealed over by over in the existing
  replay component. Everyone watches the same authoritative match.
- **Managed**: between overs, each manager can change bowling
  for upcoming overs and reorder batters not yet in. These are real engine
  inputs. A decision timer and auto-defaults stop anyone stalling.

Each fixture is one simulated match (seeded, so it can be replayed and
audited), not an average of many. The season is played, not predicted.

## Champion and awards

The winner of the final is the champion. At the end of the season, from the
season's own simulated matches:

| Award | Rule |
|---|---|
| Orange Cap | Most runs |
| Purple Cap | Most wickets (fewest runs conceded breaks a tie) |
| Most valuable player | Most total impact: runs, plus wickets at the measured cost of a wicket (about 7 runs) |
| Super striker | Highest strike rate, minimum 100 balls faced |
| Most sixes | Most sixes |
| Best economy | Lowest economy, minimum 20 overs |
| Emerging player | Best impact by a player aged 23 or under, using birth dates from `Data/player_dob.csv` |
| Best buy | Most impact per crore spent at the auction |
| Player of the match | Each match: highest impact in that match |

Awards that would need data the simulation does not produce (fielding,
fair play) are left out.

## Records

Standings, net run rate, leading run scorers and wicket takers, team and
player season stats, auction ledger, and an export of everything (CSV and
JSON). A season can be archived and browsed later.

## Validation before release

1. Auction: concurrency tests (simultaneous bids, retries, disconnects,
   pause), purse and squad invariants after every event, no double sales.
2. Value model: does simulated value rank players in a way that matches
   real outcomes in a later season?
3. Home advantage: test with the real data whether teams do better at home
   beyond what the ground and players explain. Include it only if it holds
   up on unseen seasons.
4. Season: fixture generator property tests (every pair, balance, no self
   matches).
5. Load: ten franchises bidding at once on the smallest paid server.

## Build order

1. Game server skeleton, rooms, lobby, guest identity, reconnection.
2. Player pool, nationality data, roles, simulated value, base prices.
3. Live auction with rules, timer, pause, sets, unsold round.
4. AI managers.
5. Squads, lineups, captains, hidden submission.
6. Fixtures, instant and live matches, standings, playoffs, records.
7. Managed matches, helpers, exports, archive.
8. Hosting, navbar link, docs.

## Open decisions

1. Hosting: which provider for the game server and Postgres (needs an
   account in your name).
2. Identity: guest names only, or optional sign-in (Google or GitHub)
   so seasons follow you between devices.
3. Pools: next season only at first, or Legends too.
4. Auction defaults: keep the IPL numbers above?
