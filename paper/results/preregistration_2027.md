# Pre-registered forward test for IPL 2027

File: `preregistration_2027.csv` (477 players), SHA-256 `2486163aaab5d08237955bccff60f17a0ff94d37aad0ecb6937973e0308cb389`.
Fixed in December 2026, after the 2027 mini auction and before the 2027 season.

Hypotheses, to be tested once the 2027 season ends:

1. H1: among players who play at least 5 matches in 2027, the rank correlation between simulated value (`value_pts`) and realised contribution (runs added per match by the same replacement-level method as `value_check.py`) is positive.
2. H2: the price (`price_lakh`; auction price or retention price) predicts realised contribution better than simulated value (difference in Spearman correlations, bootstrap 95% interval).
3. H3: conditional on price, simulated value adds no predictive power (coefficient on value in a regression of realised contribution on log price and value).

Primary sample: all players in the file who play at least 5 matches. No other tests will be reported as confirmatory.
