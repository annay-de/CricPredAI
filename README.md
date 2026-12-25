**ECO 6810 Final Project — Annay De (annay.de_phd25@ashoka.edu.in)**

This project builds a probabilistic decision-support tool for resource allocation under uncertainty. The stakeholder is an IPL franchise strategy unit facing a constrained optimisation problem: which 11 players maximise expected match performance given opponent, venue, batting order, and historical player form? The tool simulates ball-by-ball match outcomes under different XI configurations using calibrated models.

---

## Course Milestone Run

To run the grading pipeline:
uv run --with-requirements requirements.txt main.py


This writes three output files:
- `outputs/baseline_metric.json` — empirical baseline log-loss (historical average prior)
- `outputs/primary_metric.json` — primary model log-loss (XGBoost, beats baseline)
- `outputs/milestone_manifest.json` — run summary

Current result: XGBoost log-loss `1.6730` < baseline `1.7160` → `passed: true`

To run the site (Lab, Results, Matchups, Model and the auction) locally:

```
pip install -r requirements-web.txt
uvicorn web.server:app --port 7860      # open http://localhost:7860
```

Live site: https://cricpredai.onrender.com/. The original Streamlit app still
runs with `streamlit run app.py` (https://cricpredai.streamlit.app/); it points
to the new site once `NEW_SITE_URL` is set (see Deploying).

---

## What this tool does

The simulator takes a user-specified XI, venue, toss outcome, model profile, and opponent XI, then runs a ball-by-ball probabilistic simulation of both innings. The output includes a projected scorecard, score progression, and repeated-match distribution.

This is a decision analytics tool, not a score prediction app. The value is in comparing scenarios, not in producing a single point forecast.

---

## Project framing

The resource-allocation problem: a franchise has a squad of ~20 players and must select 11. Each slot has an opportunity cost. The decision is made under uncertainty about opponent strategy, venue effects, and individual player form. This project builds the simulation layer that lets an analyst quantify that uncertainty and stress-test selection choices before the decision moment (24 hours before match).

---

## Paper

`paper/paper.pdf` evaluates the simulator out of sample on 2024, 2025 and 2026 with proper scoring rules, match-clustered inference and simple benchmarks (details and reproduction steps in `paper/README.md`). Per ball it is clearly better than outcome frequencies in every season. Its forecasts of first-innings totals have no skill over last season's distribution of totals, and its pre-match win probabilities are no better than a coin flip or Elo ratings and are overconfident. Where this README describes skill on totals or win probabilities, the paper's pooled three-season results take precedence. The paper also tests whether 2027 auction prices reflect simulated player value (they do not) and pre-registers a forward test on the 2027 season.

## What changed in version 9

**Only data-based effects.** Every adjustment to a ball is learned from data and
tested on a season the models never saw. Everything else was removed:

- Removed hand-set settings: batting intent, pitch, dew, boundary size and the
  manual form column. None can be learned from scorecards, and each moved
  results as much as the model itself (intent took the same match from 189 to
  232 runs). The model's own recent form, learned from real matches, stays.
- Removed the Scout (ESPNcricinfo search, world lookup, signed players). Only
  IPL players can be picked. Other leagues still train the model.
- Removed dead code: the old one-ball-at-a-time simulator, and the
  batting-position, matchup and chase adjustments that tuning had set to zero.

**Fitted instead of assumed** (`elasticity.py`). When scoring moves (an era, the
scoring environment, a style matchup), how the change spreads over dots, ones,
twos, fours and sixes is now measured from real seasons and players. Higher-
scoring eras and faster batters get there almost entirely through sixes, with
fewer singles and twos; the old hand-set shape had singles and twos rising.

**Bowling changes learned from real captaincy** (`bowling_model.py`). A choice
model fitted on every IPL over picks who bowls next from the overs used,
spells, phase records, type, matchups with the batters in, how the bowler has
gone in the match, and the captain's own habits. On 2026 it names the actual
bowler 48% of the time (the old rules: 40%). Captain habits improve it further
(log loss 1.226 to 1.216) and are learned for 63 captains, e.g. Gambhir's
spin in the powerplay (Narine) and Dhoni's spin at the death. Each Lab side
has a captain.

**Legends** (`legends.py`). Every IPL player at their peak: their three best
seasons, judged against the league in those seasons, with dismissals charged
at the measured cost of a wicket (7.0 runs). Short records are pulled towards
the career by an amount fitted to how well one season predicts the next, so a
player with one six in one over barely moves. Legends play at the all-time
scoring level (8.45 an over), grounds play as they have across all eras, and
Impact Player is on with a switch.

**Eras.** Next season, Legends, Pre-Impact era (2008-22), Impact Player era
(2023-26), or any single season at its own run rate (the selector used to apply
the previous season's rate). The era shift is scaled so simulated totals follow
real season averages (`era_calibration.py`; ratio drift against run rate 0.0005).

**Ground slider within the tested range.** On 2026, ground strengths from 0 to
0.25 were statistically tied and 0.5 or more were measurably worse (bootstrap by
match), so the slider runs from Off to 0.25.

**New data** (sources and links in `Data/README.md`): birth dates (Wikidata),
weather during every innings (Meteostat), and match captains (Wikipedia).

**Tested and rejected.** Age, IPL experience and weather were screened as model
inputs (`feature_screen.py`): none lowered log loss on both unseen seasons, and
all three together made both worse. An innings-level check (`weather_check.py`)
found no weather effect either: evening chases do not score more when the air
is close to dew point (t = 0.03). A per-ball spread for six chances improved
log loss by 0.0002 but pushed big hitters further below their real sixes, so it
was left out. Big hitters are, if anything, slightly under-predicted (the top
quarter hit 10% more sixes than predicted in 2026).

**Accuracy, version 8 v version 9.** Each season is judged by models trained
only on earlier seasons (2025 also set the layer strengths and calibration, so
it is not independent). First innings:

| Season | Predicted (actual) | 80% band hit | CRPS | Win Brier |
| --- | --- | --- | --- | --- |
| 2024 | 176.8 v 174.7 (189.6) | 73% v 69% | 22.37 v 22.90 | 0.268 v 0.268 |
| 2025 | 190.4 v 189.5 (190.5) | 79% v 76% | 20.81 v 20.79 | 0.274 v 0.275 |
| 2026 | 197.3 v 195.6 (195.3) | 79.5% v 79.5% | 20.71 v 20.76 | 0.240 v 0.238 |

Totals and win probabilities are about as accurate as before; spreads are a
little narrower (2024 and 2025 coverage fell 3-4 points). Swapping the learned
bowling changes back to the old rules changed none of this (2024 CRPS 22.97,
2025 20.77), so it comes from the fitted shapes and recalibration. Version 8's
slightly wider spread rested on hand-set numbers, which version 9 removes by
design. Across the 216 backtested matches (2024 to 2026) the simulated favourite
won 54.0% (version 8: 50.7%).

Big totals in 2026, expected from the simulations v actual: 240+ 8.0 v 10,
260+ 3.0 v 1, 280+ 0.85 v 0, 300+ 0.19 v 0.

**Speed.** The page no longer redraws while idle (fixed full-screen layers, a
live SVG noise filter and live blur were replaced by a static background, a
texture image and a pre-blurred stadium). Idle CPU in a test browser fell from
a full core to under 1%, scrolling from 70-95 ms to 33 ms a frame, and Simulate
to results from 21 s to 8 s. Python reruns take 0.1-0.3 s.

## What changed in version 8

### Data
- IPL deliveries now come from Cricsheet: 2008 to the 2026 final (1,243 matches, 295,557 deliveries)
- Batting hand and bowling style for 800 IPL players from the Kaggle dataset (`Data/player_styles.csv`)
- Deliveries from 13 other competitions (2.38 million) train the outcome model

### Model
- New features: batting position, batting hand, bowling kind (right-arm pace, left-arm pace, off-spin, wrist spin, left-arm spin), league, and each batter's and bowler's recent form (exponentially weighted over previous matches only)
- The outcome model is fitted on 2.1 million deliveries: every IPL ball plus every ball from 13 other competitions since 2016 (league is a feature, other leagues weighted 0.5); player records and priors stay IPL-only
- Hierarchically shrunk style matchups (each batter against each bowling kind, each bowler against each hand) and shrunk head-to-head records
- A win-probability model for the batting side from match state
- Every post-hoc layer has a strength tuned on an unseen season (`tune_layers.py`)
- Fixed a long-standing bug: the bowler economy effect was inverted, so economical bowlers raised scoring

### Engine (`engine.py`)
- All simulations advance ball by ball together with one batched model call per ball: about 30x faster
- Each simulation has its own random stream, so any of them can be replayed exactly
- Impact Player substitution at the innings break, shortened matches with scaled over quotas and phases, super overs
- Era (scoring environment), manual bowling plans, start from any chase situation (version 8 also had pitch, dew, boundaries, intent and form dials; removed in version 9)
- Optimiser: hill-climbs a team's batting order or bowling options for win probability, scoring every candidate on the same random streams
- Latest 2026 XI of every franchise loads in one click (`build_teams.py`)

### Evaluation (`evaluate_holdout.py`)
Every candidate was trained on data before 2025 and scored on 2025; the winner was then
retrained on data before 2026 and judged on the 2026 season (73 matches, 17,523 deliveries).

Per-ball log loss (lower is better; the honest ceiling is close, because a single ball is mostly chance):

| Candidate | 2025 | 2026 |
| --- | --- | --- |
| IPL only, 5-year half-life | 1.6598 | 1.6804 |
| + recent form | 1.6590 | |
| + all leagues, recent form (shipped) | 1.6570 | 1.6759 |
| Baseline prior | | 1.7058 |

Shorter half-lives (2, 3 years) and LightGBM were tried and lost.

Three seasons, each judged by a model trained only on earlier data, with real XIs, the real
toss, bowling options chosen from pre-match information (not the bowlers who turned out to
bowl), and separate random streams for every match. First-innings averages, predicted v actual:

| Season | Runs | 80% band hit | Wickets | Fours | Sixes | Win Brier |
| --- | --- | --- | --- | --- | --- | --- |
| 2024 | 176.8 v 189.6 | 73% | 5.66 v 6.41 | 14.7 v 15.4 | 7.8 v 9.2 | 0.268 |
| 2025 | 190.4 v 190.5 | 79% | 6.35 v 6.44 | 16.1 v 16.1 | 9.4 v 9.3 | 0.274 |
| 2026 | 197.6 v 195.3 | 79% | 6.24 v 6.18 | 17.0 v 16.2 | 10.0 v 10.3 | 0.239 |

2024 is the hardest: scoring jumped that season (run rate 9.0 to 9.6), which no model trained on
earlier years foresees; the Era control lets a user set the scoring level directly. Layer strengths
and the simulation calibration were set on 2025, so 2025 is not an independent test of them.

| 2026 first innings (actual mean 195.3) | Predicted mean | Bias | 80% band coverage | CRPS | Win Brier |
| --- | --- | --- | --- | --- | --- |
| Shipped | 197.6 | +2.3 | 79% | 20.7 | 0.239 |
| Season-level era features | 216.3 | +20.9 | 70% | 23.6 | 0.262 |
| Era features set to 2022 | 157.1 | -38.3 | 45% | 32.2 | 0.277 |

Players over the 2026 season (at least 5 matches): season runs correlate 0.94 with the real
ones across 141 batters; season wickets 0.63 across 70 bowlers
(bowlers are harder: who bowls, and how much, is itself uncertain before the match).

**Winners are the weak spot.** Across 215 backtested matches (2024 to 2026) the simulated favourite
won 50.7% of the time, and simulated win probability does not correlate with results; a
recalibration fitted on 2025 did not carry over to 2026. Pre-match T20 results are close to a coin
flip from line-ups alone. The app says so: under every win probability it shows how often
favourites at that level actually won, and the Model page lists the full table. Totals, innings
shape and player output are where the simulator has real skill.

**Simulation calibration** (`fit_sim_calibration.py`). Per-ball calibration does not guarantee that
whole simulated innings look like real ones. Simulating every 2025 match and scaling fours, sixes
and wickets until first innings matched gave x1.06, x1.11, x1.09. On 2024 and 2026, which it never
saw, it moved runs, boundaries, wickets, CRPS and win Brier closer to reality.

Fixed along the way: run-outs dismiss the non-striker 47.5% of the time in the data (the engine
had always dismissed the striker); the Impact Player can now play the whole match; sklearn's `log_loss` sorts labels alphabetically, which did not match the
outcome column order; all metrics now use `probability.outcome_log_loss`. The bowler economy
effect in player matchups was inverted.

## Design

- Palette: Ballroom Belle #DAD2C8 (text), Decor Yellow #F6BB02, Blue Sail #2A4C9E, Red Inferno #BD1B1F and Barbera #8B011A on asphalt #0B0B0D. Team A is red, team B blue, highlights yellow.
- Type: Work Sans light for words, JetBrains Mono for numbers. Weights 300–400; the wordmark is 600. Sentence case.
- Square cards, inputs and tables; pill buttons, tabs and navigation; numbered, slanted section tags.
- The landing is the floodlit wordmark: four floodlight towers switch on over it, with a red, yellow and blue livery stripe underneath, in front of a night match at a full stadium rendered live with three.js (`web/static/stadium.js`) and seen through fluted glass. The stadium animates at most 30 frames a second, only while the landing is on screen; a still (`static/stadium_poster.webp`) shows before it loads, for reduced motion and where WebGL is missing. Scrolling opens it into the site.
- Behind every page, the Lab and the auction: a faded moving halftone screen (`web/static/halftone.js`), asphalt with a Blue Sail body and a Red Inferno glow seen through a dot grid, drifting slowly and following the pointer. WebGL at half resolution, at most 30 frames a second, only while the page is visible; a still frame for reduced motion or software-only graphics.
- The auction uses the same system (`auction/static/style.css`). Team crests are flat: one shape, a two-colour field, a keyline and one emblem, with no shine, gold trim or ornaments. Older saved crests still load.
- The site's styling lives in `web/static/site.css`; `theme.py` still styles the Streamlit app.

## Venue

Venue is a model input, but the model shrinks it heavily. A separate layer
(`venue_effects.py`) adds the part it misses. For each ground, it measures how
far outcomes sat from the model's own predictions over the last four seasons,
so a home side's strength is not credited to the ground. Each ground's effect
is pulled towards zero when it has few balls. Training attaches the layer to
new models automatically.

The strength is 0.25. Tuning on 2025 chose 0.5. On 2026, which the tuning
never saw, 0.5 made per-ball log loss and first-innings error slightly worse,
while 0.25 improved first-innings CRPS (20.735 to 20.710). Effects beyond the
model barely repeat from season to season (correlation of -0.2 between 2025
and 2026), so a stronger setting would trade accuracy for drama. With the
layer on, the same two teams score about 10 runs apart across grounds:
Chepauk and Ekana are lowest, Chinnaswamy and Eden Gardens highest.

In the Lab, the Ground panel has a slider from Off to 0.25 (the default), the
range the 2026 check supports; stronger settings were measurably less accurate
and are not offered. Below it, a line shows what the setting does to sixes,
fours and wickets at the chosen ground. In Legends the ground effects are
measured across all eras instead of the last four seasons.

## The site

One FastAPI server (`web/server.py`) serves everything:

| Path | What |
| --- | --- |
| `/` | the Lab: landing, teams, settings, simulate, optimise |
| `/results/{id}` | a run: replay, verdict, scorecard, charts, every simulation; the link can be shared |
| `/matchups`, `/model` | batter against bowler; how the model was built and checked |
| `/auction` | the multiplayer auction and season (`auction/`); old `/r/{code}` links redirect |
| `/api/lab/...` | the Lab's JSON API (`web/lab_api.py`) |

The Lab's logic is in `lab_core.py`, which both this server and the Streamlit
app use, so the same request and seed give the same numbers in either
(`tests/test_web.py` checks this). The server lays out results and the model
page as plain blocks (`web/blocks.py`); the browser draws them with Preact and
Plotly.js (cartesian bundle, loaded only when a chart is on screen). Runs are
background jobs (post, then poll). Finished runs stay in server memory; each
browser keeps the requests behind its last 12 runs, so a run the server has
forgotten is played again from the same seed. Saved teams and the form are
kept in the browser's local storage.

## Deploying

Free hosting: a Render web service (Docker, 512 MB) for the site and a Neon
Postgres database for auction rooms. Render builds the root `Dockerfile` from
`main` and redeploys on every push.

The service (`cricpredai`, https://cricpredai.onrender.com) has these
environment variables:

| Variable | Value | Why |
| --- | --- | --- |
| `DATABASE_URL` | Neon connection string (`postgresql://...?sslmode=require`) | auction rooms survive restarts and redeploys |
| `LAB_WARM` | `0` | load each player set on first use, not at start-up |
| `LAB_WORKERS` | `1` | one simulation at a time |
| `RUN_LIMIT` | `12` | finished runs kept in memory |
| `ARTIFACT_CACHE` | `2` | player sets kept loaded (the Lab and the auction share them) |
| `ADMIN_TOKEN` | a long random secret | lets an operator delete an auction room outright |

The health check path is `/health`. With these settings the site peaked at
about 410 MB locally with both player sets loaded and two 1000-simulation runs.

To set it up again: in Render choose New, Web Service, connect this
repository, pick Docker and the free plan, add the variables above and set the
health check path. Without `DATABASE_URL`, rooms live in SQLite inside the
container and are lost on every restart.

A free Render service sleeps after 15 minutes without visitors and takes
about a minute to wake on the next visit. Neon's free database also sleeps
when idle; the auction reconnects on its own.

Once the site is live, set `NEW_SITE_URL` in the Streamlit app's secrets: the
Streamlit app then shows a short pointer to the new site.

The same `Dockerfile` runs anywhere Docker runs:

```bash
docker build -t cricpredai .
docker run -p 7860:7860 -e DATABASE_URL=postgres://... cricpredai
```

## Retraining

See `Data/README.md` to rebuild the data. Then:

```bash
# 1. outcome models: one trained before 2025 (tuning), one before 2026 (judging), production
W="--extra-data Data/world_dataset.csv --drop-features impact_era env_rpo"
python train_models.py --data Data/ipl_cricsheet.csv --artifacts work/tune_wf --profiles modern --cutoff 2025-01-01 $W --skip-win-model
python train_models.py --data Data/ipl_cricsheet.csv --artifacts work/holdout_wf --profiles modern --cutoff 2026-01-01 $W --skip-win-model
python train_models.py --data Data/ipl_cricsheet.csv --artifacts artifacts --profiles modern $W
python train_models.py --data Data/ipl_cricsheet.csv --artifacts artifacts --profiles lifetime --drop-features impact_era env_rpo
# training also builds the fitted shapes, bowling-change model (with captains),
# Legends peaks and venue effects; refresh_metadata.py rebuilds just those:
python refresh_metadata.py --artifacts work/tune_wf --cutoff 2025-01-01

# 2. tune layer strengths and the simulation calibration on 2025
python venue_effects.py --artifacts work/tune_wf --cutoff 2025-01-01 --out work/venue_2025.json
python tune_layers.py --artifacts work/tune_wf --season 2025 --model xgboost \
    --venue-effects work/venue_2025.json --out work/s_new.json
python fit_sim_calibration.py --artifacts work/tune_wf --season 2025 --strengths work/s_new.json \
    --zip <ipl_json.zip> --out work/sim_calibration_new.json

# 3. judge on 2026 (and earlier seasons with their own cutoff models)
python evaluate_holdout.py --zip <ipl_json.zip> --skip-full --noera work/holdout_wf --model xgboost \
    --noera-strengths work/s_final.json --sim-calibration work/sim_calibration_new.json --out artifacts/evaluation

# 4. checks that shaped the shipped settings
python feature_screen.py          # age, experience, weather as model inputs
python weather_check.py           # weather against innings-level errors
python six_spread.py              # spread of six chances
python era_calibration.py 1.0 0.8 0.75 0.7
python build_teams.py --zip <ipl_json.zip>
```

Simulations never load raw data; they use the compact files under `artifacts/`.
`modern` applies a five-year recency half-life; `lifetime` weights every IPL
delivery equally and suits legends and cross-era matches.

## Auction

A multiplayer auction and season, in `auction/`. Friends join a room, bid for
real IPL players under IPL rules, then play a season in which every match is
simulated ball by ball by this engine.

### How a room plays

1. Lobby. Each person makes a franchise (an IPL team or their own name,
   colours, emblem and home ground). The host can fill empty places with AI
   managers, or start without any, even alone; the lobby then says the room
   is empty and that others can join at any time. The host sets the rules.
2. Auction. Every player in the pool comes up in the main round, in sets:
   marquee (the top base prices) first, then batters, wicketkeepers,
   all-rounders, pace and spin by base-price tier. Unsold players go round
   once more, on a shorter clock, only after every set is done. "All sets"
   lists every set and player with what happened to each. One button bids the
   next step (it turns dark while your bid leads); each bid resets the clock.
   The side panel shows your squad by role and what is left in the pool.
   Players are shown by their full names (Sunil Narine for SP Narine). While bidding is on, anyone who
   arrives can bring a new side (full purse, for the players still to come)
   if places are free and the room is not locked, or run a free AI side. The
   season needs at least two sides. The next player comes up a third of a second after
   each sale, with the last result shown above. The host can skip the rest
   of a set: everyone running a side votes, and if all agree within 45
   seconds its players move to the accelerated round. Timers, AI strength,
   match mode, lineup window and visibility can change at any time (Rules
   tab, or Settings beside the activity feed); purse, squad sizes and the
   pool are fixed once bidding starts.
3. Lineups. Before every match both sides get a timed window (300 seconds
   before the first match, 180 after) to submit an XI in batting order,
   five to seven bowlers, captain, Impact Player and toss call, in an editor
   laid out like the Lab's. A submitted lineup is kept for the next match.
   The captain decides who bowls when, from their own IPL captaincy record
   where there is one. After each match the season waits until the host
   clicks Next match. Matches play live by default, over by over, for
   everyone in the room. Nobody else sees it, the host included. The host can add
   or take off time or close the window; once it closes the match is locked
   and nobody can change it. Not submitted when the window closes: your saved
   default plays; no default, the automatic pick.
4. Season. League (once or home and away), then IPL playoffs or a final.
   Matches can be instant, revealed over by over, or managed (bowling and
   batting order decided between overs). Each match is one seeded
   simulation, so any result can be replayed exactly.
5. Records. Table with net run rate, leaders, awards (Orange and Purple Cap,
   most valuable player, super striker, most sixes, best economy, emerging
   player, best buy) and exports (CSV and JSON, including the full event log).

### Team logos

Each franchise picks a crest from 104 presets or makes its own: 14 shapes,
12 patterns, 75 emblems (big cats, wolves, crows, eagles, cobras, dragons,
crowns, tridents, lightning, chakra, cricket bats and more), four keylines and
any of 24 colours for the field, second colour, trim and emblem. Crests are
flat: no shine, gold trim or ornaments; older crests with ornaments still load.

On the home page, the team step offers the ten IPL sides and Make your own.
Whichever you pick, you name it, give it a short name and choose or make its
logo there, before the room exists. A renamed IPL side still plays as that
side: its right-to-match cards in a mega auction, its retained players in the
2027 mini auction. A side of your own cannot play the 2027 mini auction. A crest is a small spec drawn
as SVG in the browser (`auction/static/crest.js`), so it is instant, sharp at
any size and costs nothing to make. Emblem art: [Game-icons](https://game-icons.net)
by Lorc, Delapouite and contributors, CC BY 3.0 (see `auction/static/THIRD_PARTY.md`).
The ten IPL sides have their own presets that follow each team's colours and
motif (Chennai's yellow and blue lion, Kolkata's purple and gold helmet,
Mumbai's blue and gold chakra and so on), drawn in the same flat style. They
are not copies of the official logos, which belong to the franchises.

### IPL rules used

| Rule | Value |
|---|---|
| Purse | ₹120 cr (mega auction) |
| Squad | 18 to 25 players, at most 8 overseas, at most 4 overseas in an XI (Impact Player included) |
| Base prices | ₹30 lakh to ₹2 cr (30, 40, 50, 75 lakh; 1, 1.25, 1.5, 2 cr) |
| Bid steps | 5 lakh to ₹1 cr, 10 lakh to ₹2 cr, 20 lakh to ₹5 cr, 25 lakh above |
| Purse reserve | a bid must leave enough to reach the minimum squad at base prices |
| Right to match (mega) | the player's last IPL team may match the winning bid; the winner then gets one final raise, which the card holder may match or let go |
| Overseas pay cap (mini) | an overseas player is paid at most ₹18 cr; the purse is charged the full bid |

Sources: [ESPNcricinfo auction FAQ](https://www.cricinfo.com/story/ipl-auction-2026-faqs-when-where-who-and-how-much-1515453),
[the ₹18 cr overseas cap](https://www.crictracker.com/cricket-news/why-overseas-players-cannot-earn-more-than-18-crore-at-ipl-mini-auctions-2678/),
[bid steps](https://www.mykhel.com/cricket/ipl-mega-auction-2025-rules-what-is-accelerated-process-how-do-incremental-bids-work-322209.html),
[right to match](https://africa.espn.com/cricket/story/_/id/41492797/ipl-2025-auction-retention-rules-six-retentions-per-team-right-match-returns-impact-player-stay).
The room flow (one bid button with the step shown, an activity feed, a short
clock that resets on every bid) follows how popular auction games play; no
code or assets were taken from any of them.

### Player pools and value

`python -m auction.pool --pool next` and `--pool legends` build
`artifacts/auction/pool_*.json`:

- Next season: everyone who played in the last three IPL seasons (312).
  Legends (312): IPL players at their peak (the Lab's Legends era) with at
  least 25 IPL matches, 600 runs or 25 wickets, or a standout recent season
  (300 runs, 150 at a strike rate of 150, or 12 wickets since the season
  before last). Legends base prices follow career standing (runs, wickets,
  matches); Next season's follow simulated value.
- Role from what the player did (trained roles, bowling type, stumpings).
- Country from men's internationals in Cricsheet, then the Syed Mushtaq Ali
  Trophy (Indian players only), then Wikidata (`Data/player_nationality.csv`,
  built by `context_data.py`). Seven older players have no recorded country
  and are shown as such.
- Value: wins added per match. The player replaces a replacement-level
  player of the same role in a standard XI of median players; the runs that
  XI adds batting and saves bowling against the median XI are measured on
  the same random streams and turned into wins with the fitted slope of
  winning on runs. It drives base-price tiers and the AI managers. It is
  never shown to players, so nobody can read the model's ranking.

### Checks

- `tests/test_auction.py`: bid steps, purse reserve, overseas and domestic
  places, simultaneous and retried bids, pause, fixtures for 2 to 10 sides,
  standings, playoffs, right to match, the overseas pay cap, and a league
  match matching the engine ball for ball (and managed changes leaving earlier
  overs untouched).
- `tests/e2e_auction.py`: a whole room against a live server.
- `tests/load_auction.py`: ten people bidding at once for 90 seconds: replies
  in 7.8 ms (median), 9.9 ms (95th percentile), no double sales.
- `home_advantage.py`: no home advantage beyond the ground and the players
  (home sides won 50.0% against 49.4% predicted on 2024 to 2026), so none is
  added.
- `value_check.py`: on 2026, values from a model trained before 2026 rank players' actual contribution at 0.06 to 0.09 (Spearman), against 0.03 to 0.13 for the previous season and 0.10 to 0.17 for the last three seasons. A season barely agrees with itself (odd against even matches: 0.10), so this test cannot separate them; value is a model estimate, not a proven ranking.

### The 2027 mini auction

A third pool plays the real 2027 mini auction (16 December 2026): the
official list of 296 players in the IPL's set order (set 1 of capped
batters, all-rounders, wicketkeepers, fast bowlers and spinners, then the
uncapped sets, then set 2, and so on), official base prices, mini-auction
rules, and every side starting with the players it kept and the purse it
had left. Sides must be one of the ten teams. Data: the iplt20players.com
IPL auction dataset (CC BY 4.0); see `Data/README.md`. Players with no T20
record in our data play as a typical player of the league in their role.

### Closing rooms

The host can close a room: bidding and matches stop, it leaves the public
list and takes no one new, and its squads, results and records stay
readable. The public list also leaves out rooms with nobody connected. An
operator can delete a room outright with
`DELETE /auction/api/admin/rooms/{code}` and the `X-Admin-Token` header,
when `ADMIN_TOKEN` is set on the server.

### Running and hosting

The auction is part of the site: run the site (above) and open `/auction`.
It is mounted from `auction/server.py`, which can also run on its own
(`uvicorn auction.server:app`). Rooms are kept in Postgres when
`DATABASE_URL` is set (Neon in production) and in SQLite (`AUCTION_DATA`)
otherwise. Progress and decisions: `docs/auction_progress.md`; the original
brief: `docs/auction_spec.md`.

## Data

See `Data/README.md` for every source with links, coverage, and how to rebuild
the data, including birth dates, weather and captains (`context_data.py`).
