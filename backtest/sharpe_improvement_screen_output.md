# Sharpe-improvement screen (1990–2026)

## 1. Signal tweaks (TQQQ sleeve only)

| Strategy | CAGR | Sharpe | MaxDD | Calmar | Sharpe 90–07 | Sharpe 08–26 | 10y avg CAGR | 10y worst CAGR | 10y avg Sharpe | 2022 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| D — production (dual + 8%/60d stop) | 21.4% | 0.64 | -65% | 0.33 | 0.67 | 0.62 | 26.2% | -3.8% | 0.72 | -34% |
| C — dual, no stop | 24.2% | 0.67 | -85% | 0.29 | 0.68 | 0.66 | 28.7% | -6.0% | 0.72 | -50% |
| D + exit while VIX > 30 | 19.0% | 0.60 | -65% | 0.29 | 0.63 | 0.58 | 23.6% | -3.1% | 0.68 | -34% |
| D + exit while VIX > 35 | 21.1% | 0.64 | -65% | 0.33 | 0.67 | 0.61 | 26.0% | -2.6% | 0.71 | -34% |
| D, gear down to 1.5x while VIX > 30 | 20.3% | 0.62 | -65% | 0.31 | 0.65 | 0.61 | 25.0% | -3.4% | 0.70 | -34% |
| Lookback ensemble SMA(150, 200, 250) + stop | 19.2% | 0.60 | -65% | 0.30 | 0.67 | 0.54 | 24.3% | -5.3% | 0.68 | -39% |
| Lookback ensemble SMA(100, 150, 200, 250) + stop | 18.0% | 0.58 | -72% | 0.25 | 0.63 | 0.54 | 22.2% | -7.6% | 0.65 | -43% |
| D + exit while Baa spread +50bp/63d | 21.4% | 0.64 | -65% | 0.33 | 0.66 | 0.64 | 26.3% | -1.0% | 0.73 | -34% |
| D, stop 6%/60d (sensitivity) | 14.6% | 0.53 | -68% | 0.22 | 0.55 | 0.52 | 16.7% | -6.5% | 0.58 | -25% |
| D, stop 10%/60d (sensitivity) | 19.2% | 0.60 | -89% | 0.21 | 0.52 | 0.72 | 22.6% | -8.2% | 0.68 | -38% |
| D, stop 8%/20d (sensitivity) | 19.7% | 0.61 | -88% | 0.22 | 0.54 | 0.71 | 22.0% | -11.8% | 0.66 | -47% |

## 2. Bonds: out-of-market sleeve and permanent slice

| Strategy | CAGR | Sharpe | MaxDD | Calmar | Sharpe 90–07 | Sharpe 08–26 | 10y avg CAGR | 10y worst CAGR | 10y avg Sharpe | 2022 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| D — production | 21.4% | 0.64 | -65% | 0.33 | 0.67 | 0.62 | 26.2% | -3.8% | 0.72 | -34% |
| D, out-of-market → long Treasuries | 23.8% | 0.68 | -63% | 0.38 | 0.72 | 0.64 | 29.5% | 1.6% | 0.77 | -51% |
| D, out-of-market → Treasuries if 126d mom > 0 | 23.5% | 0.68 | -64% | 0.37 | 0.71 | 0.65 | 29.2% | 0.4% | 0.76 | -29% |
| 80% [D, out→T] + 20% Treasuries 2x | 22.2% | 0.70 | -58% | 0.38 | 0.75 | 0.64 | 27.2% | 4.9% | 0.80 | -51% |
| 70% [D, out→T] + 30% Treasuries 2x | 20.9% | 0.71 | -58% | 0.36 | 0.77 | 0.64 | 25.6% | 6.3% | 0.82 | -51% |
| **80% [D, out→T mom] + 20% Treasuries 2x mom** (candidate) | 22.2% | 0.70 | -55% | 0.40 | 0.73 | 0.68 | 26.8% | 2.6% | 0.80 | -23% |
| 70% [D, out→T mom] + 30% Treasuries 2x mom | 21.0% | 0.72 | -50% | 0.42 | 0.75 | 0.69 | 25.2% | 3.4% | 0.82 | -20% |
| 75% [C, out→T mom] + 25% Treasuries 2x mom | 23.9% | 0.71 | -68% | 0.35 | 0.74 | 0.70 | 28.1% | 0.4% | 0.79 | -35% |

## 3. Gold era (2005–2026 only; gold futures start 2000)

| Strategy | CAGR | Sharpe | MaxDD | Calmar | 10y avg CAGR | 10y worst CAGR | 10y avg Sharpe | 2022 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| D — production | 16.1% | 0.57 | -51% | 0.31 | 26.5% | 15.6% | 0.79 | -34% |
| Candidate (80% D-out→T-mom + 20% T 2x mom) | 16.6% | 0.63 | -46% | 0.36 | 25.8% | 15.3% | 0.88 | -23% |
| 80% [D, out→T mom] + 20% Gold 2x | 19.3% | 0.69 | -43% | 0.45 | 26.0% | 18.7% | 0.88 | -24% |
| 70% [D, out→T mom] + 15% T 2x mom + 15% Gold 2x | 17.9% | 0.70 | -38% | 0.48 | 24.5% | 16.9% | 0.92 | -21% |

> Screen only: pre-tax, monthly-rebalanced mixes, single path + 10-year monthly-stepped rolling windows (overlapping). Sharpe at rf = 0, daily, 252d.
