# Data

Raw data is not committed. The trained runtime artifacts are, so the app never
reads raw data.

## Sources

| What | Source | Coverage |
| --- | --- | --- |
| IPL deliveries | [Cricsheet](https://cricsheet.org) `ipl_male_json.zip` | 2008-04-18 to 2026-05-31: 1,243 matches, 295,557 deliveries |
| Other T20 deliveries | Cricsheet: PSL, Big Bash, CPL, BPL, LPL, SA20, ILT20, MLC, T20 Blast, Super Smash, Syed Mushtaq Ali, CSA T20, T20Is | 10,352 matches, 2.38 million deliveries, 8,074 players |
| Batting hand, bowling style | Kaggle `maratheabhishek/ipl-dataset-2008-to-2025` (`players-data-updated.csv`, per-delivery style columns) | 800 IPL players; committed as `Data/player_styles.csv` |

Kaggle downloads work without an account for this public dataset
(`kagglehub`). Cricsheet needs no account.

## Rebuild everything

```bash
python -m pip install -r requirements-training.txt

# player styles (Kaggle)
python Data/download_dataset.py                   # -> Data/ipl_dataset/
python Data/build_player_styles.py               # -> Data/player_styles.csv

# deliveries (Cricsheet)
python cricsheet_ingest.py --leagues ipl --output Data/ipl_cricsheet.csv
python cricsheet_ingest.py --leagues ipl psl bbl cpl bpl lpl sat ilt mlc ntb ssm sma ctc t20s \
    --output Data/world_dataset.csv

# world player index and league factors -> artifacts/world/
python world_index.py --data Data/world_dataset.csv
```

Then follow "Retraining" in the top-level README.
