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

To launch the interactive decision-support app:
streamlit run app.py


Live deployment: https://cricpredai.streamlit.app/

---

## What this tool does

The simulator takes a user-specified XI, venue, toss outcome, model profile, and opponent XI, then runs a ball-by-ball probabilistic simulation of both innings. The output includes a projected scorecard, score progression, and repeated-match distribution.

This is a decision analytics tool, not a score prediction app. The value is in comparing scenarios, not in producing a single point forecast.

---

## Project framing

The resource-allocation problem: a franchise has a squad of ~20 players and must select 11. Each slot has an opportunity cost. The decision is made under uncertainty about opponent strategy, venue effects, and individual player form. This project builds the simulation layer that lets an analyst quantify that uncertainty and stress-test selection choices before the decision moment (24 hours before match).

---

## What changed in version 8

### Data
- IPL deliveries now come from Cricsheet: 2008 to the 2026 final (1,243 matches, 295,557 deliveries)
- Batting hand and bowling style for 800 IPL players from the Kaggle dataset (`Data/player_styles.csv`)
- A world index of 8,074 players across 14 competitions (2.38 million deliveries), translated to IPL terms by league factors estimated from players who appear in more than one league (`world_index.py`)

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
- Era (scoring environment), pitch, dew and boundary size; batting intent by phase; form per player; manual bowling plans; start from any chase situation
- Optimiser: hill-climbs a team's batting order or bowling options for win probability, scoring every candidate on the same random streams
- Latest 2026 XI of every franchise loads in one click (`build_teams.py`)
- Bowling type inferred for 2,287 non-IPL bowlers from their records (`infer_styles.py`): pace or spin right 92% of the time on held-out IPL bowlers, exact type 62%; batting hand cannot be read from scorecards and stays a manual choice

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

- Dark asphalt base with the race palette: Ballroom Belle #DAD2C8 (text), Red Inferno #BD1B1F (team A, navigation, main action), Blue Sail #2A4C9E (team B, selections, tabs, section tags, card and table lines; #5E80D6 for lines on dark), Decor Yellow #F6BB02 (numbers, highlights, wickets), Barbera #8B011A (stands, depth).
- Race-broadcast details: numbered slanted section tags, skewed headings, a skewed win-probability bar and a carbon weave behind everything. No coloured accent borders or call-out stripes.
- Type is Work Sans for words and JetBrains Mono for numbers. Both are served from `static/fonts`, with weights 300–400 only.
- Cards and inputs have square corners. Buttons and tags are pills. Motion uses `cubic-bezier(0.19,1,0.22,1)`.
- The Lab opens on a night stadium behind lightly frosted, fluted glass. Five start lights go on and off, then the livery stripe sweeps in. As in Alt Carbon, the stadium stays pinned while the title lifts away, and the rest of the page rises over it as a sheet with rounded top corners that widens to full width (CSS scroll-driven animation). `render_stadium.py` renders `static/stadium.jpg` and `static/stadium_tall.jpg`.
- All styling lives in `theme.py`. Static files need `server.enableStaticServing = true` in `.streamlit/config.toml`.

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

In the Lab, Conditions has a Ground effect slider: Off, Tested (0.25, the
default), Strong, Full and Extra. Below it, a line shows what the current
setting does to sixes, fours and wickets at the chosen ground. At Chepauk,
the same two teams average 206 with it Off, 204 at Tested and 193 at Extra.

## Deploying

### Streamlit Cloud

Deploy `app.py` on Streamlit Cloud. The app loads saved artefacts from `artifacts/` and does not require `IPL.csv` at runtime.

1. Push the repository to GitHub.
2. Connect the repo in Streamlit Cloud.
3. Set the app entrypoint to `app.py` if prompted.

### Docker

A `Dockerfile` and `.dockerignore` are included for container-based deployment.

Build and run locally:

```bash
docker build -t cricpredai .
docker run -p 8501:8501 cricpredai
```

On platforms that use `Procfile`, the provided `Procfile` starts the app with:

```bash
web: streamlit run app.py --server.port=$PORT --server.address=0.0.0.0
```

## Retraining

See `Data/README.md` to rebuild the data. Then:

```bash
# 1. tune layer strengths on 2025 with models that never saw it
python train_models.py --data Data/ipl_cricsheet.csv --artifacts work/tune_noera --profiles modern \
    --cutoff 2025-01-01 --drop-features impact_era env_rpo --skip-win-model --extra-data Data/world_dataset.csv
python venue_effects.py --artifacts work/tune_noera --cutoff 2025-01-01 --out work/venue_2025.json
python tune_layers.py --artifacts work/tune_noera --season 2025 --out work/strengths_noera.json \
    --venue-effects work/venue_2025.json

# 2. judge on 2026 (era-feature variant for comparison)
python train_models.py --data Data/ipl_cricsheet.csv --artifacts work/tune_full --profiles modern \
    --cutoff 2025-01-01 --skip-win-model
python tune_layers.py --artifacts work/tune_full --season 2025 --out work/strengths_full.json
python train_models.py --data Data/ipl_cricsheet.csv --artifacts work/holdout_full --profiles modern --cutoff 2026-01-01
python train_models.py --data Data/ipl_cricsheet.csv --artifacts work/holdout_noera --profiles modern \
    --cutoff 2026-01-01 --drop-features impact_era env_rpo --skip-win-model
python evaluate_holdout.py --zip <cricsheet ipl_json.zip> \
    --full-strengths work/strengths_full.json --noera-strengths work/strengths_noera.json

# 3. production models on everything
python train_models.py --data Data/ipl_cricsheet.csv --artifacts artifacts --profiles modern \
    --drop-features impact_era env_rpo --strengths work/strengths_noera.json \
    --extra-data Data/world_dataset.csv
python train_models.py --data Data/ipl_cricsheet.csv --artifacts artifacts --profiles lifetime \
    --drop-features impact_era env_rpo --strengths work/strengths_noera.json
python build_teams.py --zip <cricsheet ipl_json.zip>
python validate_simulator.py --data Data/ipl_dataset --profile modern --simulations 800
```

Simulations never load raw data; they use the compact files under `artifacts/`.
`modern` applies a five-year recency half-life; `lifetime` weights every IPL
delivery equally and suits legends and cross-era matches.

## World players

`artifacts/world/` holds every player Cricsheet covers in 14 T20 competitions,
with league factors that translate their records into IPL terms. The Scout
searches it offline and signs players with a delivery-based profile; signed
players appear in the Lab player list.

## Data

See `Data/README.md` for the exact Kaggle source, current date coverage, and
future-season update workflow.
