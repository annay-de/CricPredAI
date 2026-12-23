# Data

Large raw delivery files are not committed; small derived tables are. The
trained runtime artifacts are committed too, so the app never reads raw data.

## Sources

| What | Source | Coverage | File |
| --- | --- | --- | --- |
| IPL deliveries | [Cricsheet](https://cricsheet.org/downloads/) `ipl_male_json.zip` | 2008-04-18 to 2026-05-31: 1,243 matches, 295,557 deliveries | `ipl_cricsheet.csv` (not committed) |
| Other T20 deliveries | [Cricsheet](https://cricsheet.org/downloads/): PSL, Big Bash, CPL, BPL, LPL, SA20, ILT20, MLC, T20 Blast, Super Smash, Syed Mushtaq Ali, CSA T20, T20Is | 10,352 matches, 2.38 million deliveries | `world_dataset.csv` (not committed) |
| Batting hand, bowling style | [Kaggle `maratheabhishek/ipl-dataset-2008-to-2025`](https://www.kaggle.com/datasets/maratheabhishek/ipl-dataset-2008-to-2025) | 800 IPL players | `player_styles.csv` |
| Player register (IDs) | [Cricsheet register](https://cricsheet.org/register/) | every player in the deliveries | used to join the rest |
| Birth dates | [Wikidata](https://www.wikidata.org) (ESPNcricinfo ID P2697 to date of birth P569), via the [query service](https://query.wikidata.org) | 97% of IPL players, 61% of all | `player_dob.csv` |
| Weather during each innings | [Meteostat](https://meteostat.net/en/) bulk hourly station data (CC BY-NC 4.0); nearest station with records, located with the [Open-Meteo geocoder](https://open-meteo.com/en/docs/geocoding-api) | 92% of IPL innings | `match_weather.csv` |
| Captains | Wikipedia [List of Indian Premier League captains](https://en.wikipedia.org/wiki/List_of_Indian_Premier_League_captains) and season pages, matched to each XI | 60% of team-matches overall; 94 to 98% of 2024 to 2026 | `match_captains.csv` |

Notes:

- Birth dates implying an age under 13 or over 50 at any match are blanked
  (6 Wikidata errors, e.g. a 1972 date for a player born in 1992).
- A match's captain is the listed captain who played in it. When two listed
  captains played (mostly handover seasons), the season page decides for
  2020 and 2024 to 2026; otherwise the captain is left blank rather than guessed.
- Innings weather averages the station's hourly readings over the innings
  window (local time): evening games 19:30 to 22:45, afternoon games 15:30 to
  18:45; on a double-header day the lower match number is the afternoon game.

Kaggle downloads work without an account for this public dataset
(`kagglehub`). Cricsheet, Wikidata, Wikipedia and Meteostat need no account.

## What is used where

- Model inputs: deliveries, styles. Birth dates, experience and weather were
  tested as model inputs and rejected (see the top-level README).
- Bowling changes: deliveries and captains (`bowling_model.py`).
- Legends: deliveries (`legends.py`).
- Weather and birth dates stay for the tests that rejected them
  (`feature_screen.py`, `weather_check.py`).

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

# birth dates, weather, captains
python context_data.py --zip <ipl_male_json.zip>
```

Then follow "Retraining" in the top-level README.

## IPL 2027 mini auction (official list)

`ipl2027_auction_list.csv` (the official list: number, set, base price,
origin, result), `ipl2027_retained.csv` (each team's players kept going into
the auction, with prices) and `ipl2027_purses.csv` (each team's purse going
in) come from the IPL auction dataset by iplt20players.com, version 1
(17 December 2026), licensed CC BY 4.0: https://iplt20players.com/data
(DOI 10.5281/zenodo.25362035). Match figures in that dataset are from
Cricsheet (ODC-BY). Rebuild with `python -m auction.tools.ipl2027_data DIR`,
where DIR holds the dataset's players.csv and the site's 2027 auction pages.

Players are matched to the model's names by Cricsheet ID only; 96 of the
296 listed players and 173 of the 181 retained ones match. The rest (mostly
uncapped) have no T20 record in our data and play as a typical player of
the league in their role. `python -m auction.pool_2027` builds
`artifacts/auction/pool_mini2027.json` from these files.
