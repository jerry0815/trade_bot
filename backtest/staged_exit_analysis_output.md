# A2 staged-exit analysis (data through 2026-12-04)

3x ^NDX, expense 0.95%, ^GSPC signal ticker; 10-yr rolling = 368 monthly windows (1986-04-29 - 2016-11-28 starts). Long run = 1990-01-02 -> 2026-12-04.

## Headline (vs user's expected, data through 2026-12-01)

| Config | YTD 2026 | (exp) | YTD maxDD | 10y avg CAGR pre-tax | 10y avg after-tax | (exp; D pre / C after) | Sharpe 1990- | (exp) | Trades/yr (all) | Round trips/yr | Buys/yr | (exp) |
| :-- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| C | -30.5% | -30% | -53.5% | 28.37% | 26.27% | 26.3% | 0.67 | 0.67 | 0.76 | 0.38 | 0.38 | 0.7 |
| C+A2 | -23.0% | -21% | -53.5% | 29.31% | 27.24% | 27.2% | 0.69 | 0.69 | 1.08 | 0.35 | 0.38 | 1.1 |
| D | -34.2% | -34% | -46.1% | 26.48% | 21.70% | 26.5% | 0.64 | 0.64 | 1.46 | 0.73 | 0.73 | 1.4 |
| D+A2 | -25.3% | -23% | -48.6% | 28.62% | 23.65% | 28.6% | 0.67 | 0.68 | 2.14 | 0.70 | 0.73 | 2.1 |

YTD = calendar YTD from the 2025-12-31 close to the latest close (lump sum, pre-tax). Alt (lump sum bought at the 2026-01-02 open): C -32.8%, C+A2 -25.5%, D -36.3%, D+A2 -27.8%.

Trades/yr (all) = every exposure change (entry, sell 2/3, buy back, sell 1/3, exit) over the 1990- run; Round trips/yr = entries from cash (= engine total_trades); Buys/yr = entries + buy-backs.

## All variants

Primary metric: D-family pre-tax, C-family after-tax (engine tax model).

| Variant | YTD 2026 | 10y avg pre | 10y avg after | 10y worst (primary) | 10y med (primary) | 10y worst DD | 10y avg Sharpe | Sharpe 1990- | CAGR 1990- | maxDD 1990- | Trades/yr | Round trips/yr | Avg exposure |
| :-- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| C | -30.5% | 28.37% | 26.27% | -7.1% | 27.06% | -84.9% | 0.71 | 0.67 | 24.41% | -84.9% | 0.76 | 0.38 | 0.78 |
| C+A2 | -23.0% | 29.31% | 27.24% | -6.4% | 28.40% | -84.2% | 0.72 | 0.69 | 25.99% | -84.1% | 1.08 | 0.35 | 0.79 |
| D | -34.2% | 26.48% | 21.70% | -2.8% | 26.36% | -64.8% | 0.72 | 0.64 | 21.60% | -64.8% | 1.46 | 0.73 | 0.68 |
| D+A2 | -25.3% | 28.62% | 23.65% | -0.5% | 28.32% | -64.5% | 0.75 | 0.67 | 23.75% | -62.9% | 2.14 | 0.70 | 0.70 |

## Tax-bias check (C family, lot-level model)

Independent re-simulation (real units + cash). 'engine-style' taxes only full exits on the whole gain (the engine's rule); 'lot' taxes every sale FIFO with loss carryforward. Bias = engine-style minus lot.

| Variant | Engine after-tax (10y avg) | Model pre-tax | Model engine-style | Model lot | Bias (pp) | Corrected = engine - bias | 1990- engine-style CAGR | 1990- lot CAGR | Avg buy-backs / 10y window | Windows with >=1 buy-back | Avg partial sales / window |
| :-- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| C | 26.27% | 28.38% | 26.28% | 26.48% | -0.20 | 26.46% | 21.96% | 22.19% | 0.00 | 0% | 0.00 |
| C+A2 | 27.24% | 29.04% | 26.98% | 27.10% | -0.11 | 27.35% | 23.32% | 23.42% | 0.02 | 2% | 3.03 |

## What the kept 1/3 earns (exit day open -> day-20 open, ^NDX 1x)

| Base | Exits since 1990 | Mean | Median | % positive | Re-entries inside 20d |
| :-- | --: | --: | --: | --: | --: |
| C | 13 | +4.33% | +4.90% | 77% | 1 |
| D | 26 | +3.04% | +4.76% | 65% | 1 |

C exits: 1990-02-21 +5.8%; 1990-08-20 -3.7%; 1994-04-19 +0.0%; 2000-10-11 +7.1%; 2004-08-09 +4.7%; 2008-01-18 -3.2%; 2010-07-01 +5.8%; 2011-08-09 +4.9%; 2015-08-25 +2.2%; 2018-11-21 -4.8%; 2022-02-24 +11.2%; 2025-04-04 +10.6%; 2026-03-30 +15.8% (re-entry)

D exits: 1990-01-23 -1.4%; 1990-08-07 -3.3%; 1994-04-05 +0.4%; 1997-04-03 +11.6%; 1997-10-28 +5.2%; 1998-08-05 -7.8%; 1999-08-09 +13.3%; 2000-02-22 +7.3%; 2000-10-11 +7.1%; 2004-08-09 +4.7%; 2007-08-15 +5.7%; 2008-01-09 -10.0%; 2010-02-09 +8.3%; 2010-05-21 +9.4%; 2011-08-03 -2.0%; 2012-05-18 +2.4%; 2015-08-25 +2.2%; 2018-02-09 +11.4%; 2018-10-25 -5.3%; 2020-02-28 -5.9%; 2020-09-22 +5.4%; 2022-01-24 -1.9%; 2023-10-24 +8.7%; 2024-08-06 +4.9%; 2025-03-11 -7.1%; 2026-03-30 +15.8% (re-entry)

## Entry speed (why staged entry hurts)

Mean ^NDX 1x return from the entry-day open, over 13 C entries since 1990, vs the unconditional mean over the same horizon:

| Horizon | After entry | Unconditional |
| :-- | --: | --: |
| 5d | +1.37% | +0.32% |
| 10d | +2.60% | +0.63% |
| 20d | +4.46% | +1.27% |
| 60d | +6.86% | +3.95% |

## Trade-count breakdown, 1990- run

| Variant | entries from cash | full exits | partial sells | partial / ramp buys | of which buy-backs to full | all |
| :-- | --: | --: | --: | --: | --: | --: |
| C | 14 | 14 | 0 | 0 | 0 | 28 |
| C+A2 | 13 | 12 | 14 | 1 | 1 | 40 |
| D | 27 | 27 | 0 | 0 | 0 | 54 |
| D+A2 | 26 | 25 | 27 | 1 | 1 | 79 |

