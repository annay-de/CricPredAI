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

Current result: XGBoost log-loss `1.6843` < baseline `1.7160` → `passed: true`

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
- New features: batting position, batting hand, bowling kind (right-arm pace, left-arm pace, off-spin, wrist spin, left-arm spin)
- Hierarchically shrunk style matchups (each batter against each bowling kind, each bowler against each hand) and shrunk head-to-head records
- A win-probability model for the batting side from match state
- Every post-hoc layer has a strength tuned on an unseen season (`tune_layers.py`)
- Fixed a long-standing bug: the bowler economy effect was inverted, so economical bowlers raised scoring

### Engine (`engine.py`)
- All simulations advance ball by ball together with one batched model call per ball: about 30x faster
- Each simulation has its own random stream, so any of them can be replayed exactly
- Impact Player substitution at the innings break, shortened matches with scaled over quotas and phases, super overs
- Era (scoring environment), pitch, dew and boundary size; batting intent by phase; form per player; manual bowling plans; start from any chase situation

### Evaluation (`evaluate_holdout.py`)
Models trained only on data before 2026, judged on the 2026 season (73 matches, 17,523 deliveries):

| | First-innings mean (actual 195.3) | Bias | 80% band coverage | CRPS | Win Brier |
| --- | --- | --- | --- | --- | --- |
| Shipped: no era features, tuned environment layer | 197.1 | +1.8 | 86% | 20.7 | 0.238 |
| Era features | 230.1 | +34.7 | 56% | 30.1 | 0.264 |
| Era features set to 2022 | 149.3 | -46.0 | 38% | 37.6 | 0.275 |

Simulated 2026 first innings against the real ones: wickets 6.18 v 6.18, all out 11% v 10%,
fours 16.7 v 16.2, sixes 8.8 v 10.3 (2026 hit more sixes than any trend predicted).

Per ball on 2026, XGBoost with tuned layers scores 1.6804 log loss (baseline prior 1.7034;
LightGBM tried and lost, 1.694). Layer strengths were tuned on 2025 with models trained
before 2025: scoring environment 1.25, chase calibration 0.75, batting position 0.5,
style matchups 0.25, head-to-head 0.25, player matchup 0 (the outcome model already carries
player identity). Players the model has never seen always get their profile applied.

Fixed in this version: sklearn's `log_loss` sorts labels alphabetically, which did not
match the outcome column order, so earlier reported log losses and the calibration
search were wrong; all metrics now use `probability.outcome_log_loss`.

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
    --cutoff 2025-01-01 --drop-features impact_era env_rpo --skip-win-model
python tune_layers.py --artifacts work/tune_noera --season 2025 --out work/strengths_noera.json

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
python train_models.py --data Data/ipl_cricsheet.csv --artifacts artifacts --profiles modern lifetime \
    --drop-features impact_era env_rpo --strengths work/strengths_noera.json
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
