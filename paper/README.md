# Paper

**Skill per ball, noise per match: an out-of-sample evaluation of a T20 cricket simulator, with evidence from the IPL auction.**

`paper.pdf` is the compiled paper; `paper.tex` and `references.bib` are the source. Every table is generated into `tables/` and every number in the text is a macro in `tables/macros.tex`, written by `scripts/make_tables.py` from the files in `results/`. No number is typed by hand.

## Main results

| Level | Simulator | Best simple benchmark | Verdict |
|---|---|---|---|
| Per ball (51,901 deliveries, 2024–26) | log loss 1.6675 | outcome frequencies 1.7023 | better, t = 22.5 (clustered by match) |
| First-innings totals (216 matches) | CRPS 21.47 | last season's totals 21.14 | no skill (p = 0.46) |
| Match result (213 matches) | Brier 0.259 | coin flip 0.250; Elo 0.251 | no skill; overconfident |
| Season runs (599 player-seasons) | mean abs. error 36.5 | history 53.1 | better (given real batting order) |
| Season wickets (309) | mean abs. error 3.31 | history 2.72 | worse |
| 2027 auction prices (68 sold) | value adds nothing | reserve price: R² = 0.38 | value not priced |

Per-ball skill splits as 29% match situation, 18% venue and matchup context, 32% player and team identities and 20% extra data, form and layers. `results/preregistration_2027.csv` fixes player values and prices before the 2027 season for a forward test (hypotheses in `results/preregistration_2027.md`).

## Reproducing

Python packages beyond the project's: `statsmodels`, `matplotlib`, `pyarrow`. Download Cricsheet's IPL archive (`https://cricsheet.org/downloads/ipl_json.zip`) to `Data/ipl_json.zip`, or point `CRICSHEET_ZIP` at it.

From the repository root:

```
# 1. Walk-forward models (gitignored, large): one per held-out season
python train_models.py --data Data/ipl_cricsheet.csv --artifacts work/tune_wf_2024 --profiles modern --cutoff 2024-01-01 --drop-features impact_era env_rpo
python train_models.py --data Data/ipl_cricsheet.csv --artifacts work/tune_wf      --profiles modern --cutoff 2025-01-01 --drop-features impact_era env_rpo
python train_models.py --data Data/ipl_cricsheet.csv --artifacts work/holdout_wf   --profiles modern --cutoff 2026-01-01 --drop-features impact_era env_rpo

# 2. Per-delivery predictions and nested models (about 30 minutes on 4 cores)
python paper/scripts/ball_level.py
python paper/scripts/decompose.py

# 3. Statistics, tables, paper
python paper/scripts/stats_ball.py
python paper/scripts/stats_match.py
python paper/scripts/player_season.py
python paper/scripts/auction_econ.py
python paper/scripts/make_tables.py
cd paper && latexmk -pdf paper.tex
```

Steps 3 onward run from files committed in `results/` (including the match simulations in `results/inputs/`, produced by `evaluate_holdout.py`), so the statistics and the paper can be rebuilt without retraining.

## Before submitting

- Check every reference in `references.bib` against the published version.
- Add the author's email and any acknowledgements.
- The strongest missing benchmark is bookmaker odds; no free historical IPL odds were found.
