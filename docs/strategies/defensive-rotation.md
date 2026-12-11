# Defensive Rotation (dynamic momentum for the out-of-market sleeve)

[← Back to README](../../README.md) · Related: [Core Trend Signal](core-trend-signal.md) · [Trailing Stop](trailing-stop.md) · [Methodology](methodology.md)

The trend strategy sits **out of TQQQ ~30–36% of the time** (transitions and bears). In the
**tax-advantaged (401k/IRA) account only**, the out-of-market sleeve holds the strongest of four
defensive assets instead of cash:

| Asset | Role |
|---|---|
| **KMLM** | Managed futures — crisis-alpha / trend-following across commodities, FX, rates |
| **TLT** | 20+ yr Treasuries — deflationary / flight-to-safety bear hedge |
| **GLD** | Gold — inflation / currency-debasement hedge |
| **SHY** | 1–3 yr Treasuries — short-duration bonds (*not* a cash floor: it lost money in 2022) |

**The rule** (one function, `select_defensive` in
[`backtest/strat_backtest.py`](../../backtest/strat_backtest.py), shared by the live report via
`get_current_defensive_rotation()` and by the backtest):

- **Momentum** = the 126-trading-day (~6-month) **total return on adjusted prices**,
  `p[t] / p[t−126] − 1` (Adj Close, so coupons and distributions count).
- **Absolute floor:** the winner must beat **SGOV's own 126-day total return**; otherwise hold
  **SGOV** (0–3 mo T-bills). SHY is not a substitute — short-duration bonds can and did lose money.
- The holding is decided on a close and held from the next open. Rebalance cadence and
  switching band: see [Turnover](#turnover).

**Taxable account: just hold SGOV.** Rotation trades realize short-term gains, and GLD is taxed at
the collectibles rate (up to 28%), so the small pre-tax edge does not survive tax there.

> **Status: live display feature for the 401k sleeve; *not* a production default.** The
> [headline strategy numbers](methodology.md) model "out of market" as cash. **The backtest
> results below are the corrected (Adj Close) re-run, data through 2026-12-10**
> (`python -m backtest.defensive_rotation_backtest --write` →
> [`defensive_rotation_backtest_output.md`](../../backtest/defensive_rotation_backtest_output.md)).
> Live policy: **absolute floor vs SGOV + monthly rebalance** — about +3.8pp (3-asset) / +5.3pp
> (4-asset) CAGR vs holding SGOV, ~3 winner changes and ~1 actual trade a year.

---

## Backtest Results

### Corrected re-run (Adj Close, cash = SGOV ← BIL ← ^IRX; config D; data through 2026-12-10)

CAGR % / MaxDD % / Sharpe (excess over the realized cash series). Δ = rotation − hold SGOV.

| Universe / variant | out = hold SGOV | out = rotation | Δ CAGR | Δ MaxDD | Δ Sharpe | winner sw/yr (max) | trades/yr (max) |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| **3-asset 2000–2026**, daily, no floor (old rule) | 12.7 / −60.5 / 0.45 | 16.6 / −61.9 / 0.54 | +4.0 | −1.4 | +0.08 | 12.7 (28) | 4.7 (22) |
| 3-asset, + abs floor, daily | 12.7 / −60.5 / 0.45 | 16.4 / −63.0 / 0.53 | +3.8 | −2.5 | +0.08 | 14.6 (36) | 4.9 (22) |
| **3-asset, + abs floor, monthly (live)** | 12.7 / −60.5 / 0.45 | 16.5 / −59.0 / 0.53 | **+3.8** | +1.5 | +0.08 | 3.3 (8) | 1.1 (3) |
| 3-asset, + abs floor, hysteresis 2pp | 12.7 / −60.5 / 0.45 | 16.8 / −61.4 / 0.54 | +4.2 | −0.8 | +0.08 | 4.1 (10) | 1.4 (5) |
| 3-asset, + abs floor, monthly + hyst 2pp | 12.7 / −60.5 / 0.45 | 15.8 / −60.3 / 0.52 | +3.1 | +0.2 | +0.06 | 2.3 (6) | 0.9 (3) |
| **4-asset 2007–2026**, daily, no floor (old rule) | 19.1 / −50.6 / 0.60 | 25.7 / −47.8 / 0.72 | +6.6 | +2.7 | +0.12 | 17.0 (42) | 5.1 (28) |
| 4-asset, + abs floor, daily | 19.1 / −50.6 / 0.60 | 25.8 / −47.9 / 0.72 | +6.7 | +2.7 | +0.12 | 18.1 (42) | 5.2 (29) |
| **4-asset, + abs floor, monthly (live)** | 19.1 / −50.6 / 0.60 | 24.4 / −47.6 / 0.69 | **+5.3** | +3.0 | +0.10 | 2.9 (6) | 1.1 (6) |
| 4-asset, + abs floor, hysteresis 2pp | 19.1 / −50.6 / 0.60 | 26.4 / −46.1 / 0.73 | +7.3 | +4.5 | +0.13 | 4.5 (8) | 1.3 (6) |
| 4-asset, + abs floor, monthly + hyst 2pp | 19.1 / −50.6 / 0.60 | 24.2 / −47.8 / 0.69 | +5.1 | +2.8 | +0.09 | 2.2 (5) | 0.9 (3) |

D + A2 (live 401k allocation), abs floor + monthly: 3-asset +3.4pp CAGR / +0.2 MaxDD / +0.07
Sharpe; 4-asset +4.6pp / +3.1 / +0.08.

**What the fix changed.** Little, for the *delta*: the old price-only setup gives +4.4 / +5.9pp on
the same windows. The bug understated both legs (the old SGOV ← VFISX `Close` series still drifted
~+1%/yr, and TLT/SHY lost coupons too), so it roughly cancelled. Levels differ from the old table
because the reconstructed-TQQQ path was re-built on fresh data. Real-ETF check: SGOV
2024-12-10 → 2025-12-10 `Close` +0.03% vs `Adj Close` +4.26% — price-only SGOV is ~flat.

**The "≈ flat 4.5% cash" sentence is wrong.** Realized cash on D's out-of-market days earned only
**1.78%/yr (2000–) / 1.49%/yr (2007–)** — 2009–2021 was near-zero rates. D with a flat 4.5% cash
assumption gives 13.8% / 20.3% CAGR vs 12.7% / 19.1% with real SGOV-like cash, so a flat 4.5%
*overstates* the cash leg by ~1.1pp CAGR over these windows.

### Old price-only run (invalid — kept for the record)

> ⚠️ **Price-only data bug (found 2026-12).** The original script downloaded with
> `auto_adjust=False` and used `Close`, which drops every distribution. SGOV pays its yield as
> monthly distributions and its price barely moves, so the "hold SGOV" benchmark earned roughly
> **0%** instead of T-bill rates, and TLT/SHY lost their coupons (GLD / gold futures have no
> distributions and were unaffected). The cash leg lost its whole yield while the rotation lost
> coupons only when it held TLT/SHY, so the comparison was most likely tilted *toward* the
> rotation. The tables below are kept only as the record of the old run. The script now
> uses Adj Close everywhere, splices cash as SGOV ← BIL (2007) ← ^IRX T-bill accrual instead of
> VFISX (1–3 yr notes, not bills), and keeps the old setup as an explicit "old" row so the delta is
> visible.

The real ETFs are short-lived (KMLM from **Dec 2020**), so each is spliced onto a
longer proxy, **validated by daily-return correlation vs the real ETF**:

| Asset | Proxy | Proxy from | Corr vs real |
|---|---|---|---:|
| TLT | VUSTX | 1986 | 0.98 |
| GLD | GC=F (gold futures) | 2000 | 0.89 |
| SHY | VFISX | 1991 | 0.81 |
| **KMLM** | **RYMTX** | **2007** | **0.54** ⚠️ |

Applied only during the production rule's out-of-market days, best-momentum asset vs
**holding SGOV** (real 0–3 mo T-bills, spliced onto VFISX for history) — the benchmark
you'd actually park in. On the reconstructed-TQQQ production path. *Read the
difference, not the window-specific levels.*

| Window | out = hold SGOV | out = rotation | Δ CAGR | Δ Sharpe | Δ MaxDD |
| :--- | :--- | :--- | ---: | ---: | ---: |
| 3-asset (TLT/GLD/SHY), 2000–2026 | 15.9% / −60.4% / 0.46 | 19.0% / −61.9% / 0.52 | **+3.1** | +0.06 | −1.5 (worse) |
| 4-asset incl KMLM, 2007–2026 | 23.0% / −50.2% / 0.61 | 29.1% / −47.8% / 0.71 | **+6.1** | +0.10 | +2.4 |

*(CAGR% / MaxDD% / Sharpe; old price-only run — invalid.)* The original note here said
holding SGOV came out ~identical to a flat-4.5% cash assumption. That cannot be right on
price-only data (the SGOV ← VFISX `Close` series earns ~0%); the match was not a like-for-like
comparison and is withdrawn. The re-run prints the realized annual return of the cash series on
out-of-market days so this can be checked directly. A short real-ETF window (2021–2026, incl. real KMLM)
showed a bigger +10pp gap, but that is essentially one out-period (2022) — treat it as
a data point, not a trend.

## Conclusion (corrected re-run)

- The return edge survives the fix: **+3.8pp (3-asset) / +5.3pp (4-asset) CAGR and +0.08 / +0.10
  Sharpe vs holding SGOV** with the live rule (floor + monthly). Drawdown is roughly neutral
  (+1.5 / +3.0pp), not a reliable hedge.
- The absolute floor barely moves the backtest, but it makes the live pick honest: when every
  asset is losing to bills, the pick is SGOV.
- Monthly rebalance cuts winner changes from 13–17/yr (worst year 28–42) to ~3/yr (worst 6–8) and
  actual trades to ~1/yr, at a cost of ~0–1.4pp CAGR vs daily. Daily + 2pp hysteresis also meets
  ≤12/yr (worst year 8–10) with a slightly higher CAGR, but has no hard cap; monthly was chosen
  for the guaranteed ≤12 and a predictable month-end cadence. Differences between variants
  (±1pp) are within path noise.

## Conclusion (old price-only run — superseded)

- **The rotation reliably adds a little return** (~+3 to +6pp CAGR, +0.06–0.10
  Sharpe) across windows, **vs actually holding SGOV**. Defensive momentum has a mild
  positive expectancy — holding whichever of bonds/gold/managed-futures is trending
  beats parking in T-bills.
- **The drawdown / "crisis-alpha" benefit does *not* hold up.** Over the longer
  windows the max drawdown is ~neutral, and the 2008 drawdown was slightly *worse*
  with rotation than with SGOV. The eye-catching −49% → −41% drawdown cut was a
  **short-sample artifact of 2022**, where the *real* KMLM had a banner year — not a
  robust property (2008 didn't repeat it).
- **The managed-futures leg is on weak evidence.** RYMTX tracks KMLM at only 0.54
  daily-return correlation, and the whole 4-asset case leans on managed futures, so
  its long-run contribution is genuinely uncertain.

**Net:** kept as a live suggestion (a small return sweetener while parked in cash),
and it means the cash-modeled headline numbers slightly *understate* returns. But it
is **not** the drawdown hedge the short window implied, so it is not integrated as a
production default and the headline strategy stands on the trend rule + trailing stop.

## Turnover

Target: **≤ 12 switches a year**. The backtest counts two numbers per variant: (i) changes of
the rotation winner on every day, in or out of TQQQ, and (ii) the trades the account actually
makes — changes of the held asset on consecutive out-of-market days. Variants compared, all via
`select_defensive` kwargs: daily with no floor (the old rule), `abs_threshold=True` daily,
`+ rebalance="monthly"`, `+ hysteresis=0.02`, and monthly + hysteresis.

| Rule | 3-asset winner sw/yr (worst yr) | 3-asset trades/yr | 4-asset winner sw/yr (worst yr) | 4-asset trades/yr |
| :--- | ---: | ---: | ---: | ---: |
| Before (daily, no floor) | 12.7 (28) | 4.7 (22) | 17.0 (42) | 5.1 (28) |
| + abs floor, daily | 14.6 (36) | 4.9 (22) | 18.1 (42) | 5.2 (29) |
| + floor, monthly (**live**) | 3.3 (8) | 1.1 (3) | 2.9 (6) | 1.1 (6) |
| + floor, hysteresis 2pp | 4.1 (10) | 1.4 (5) | 4.5 (8) | 1.3 (6) |
| + floor, monthly + hyst 2pp | 2.3 (6) | 0.9 (3) | 2.2 (5) | 0.9 (3) |

Live: `ROTATION_POLICY = dict(abs_threshold=True, rebalance="monthly", hysteresis=0.0)` in `bot.py`.

## Caveats

- Single continuous path (26-year rolling isn't possible — gold/managed-futures proxies
  don't reach back far enough); the reconstructed-TQQQ leg drives the in-market return.
- No trading costs or bid/ask; at a few switches a year in liquid ETFs this is small.
- The live report reads the pick from `get_current_defensive_rotation()` (one shared rule with
  the backtest); `show_recent_signals.py` uses the same `select_defensive` rule.

## Further reading

- [`backtest/defensive_rotation_backtest.py`](../../backtest/defensive_rotation_backtest.py) — the proxy-spliced, validated backtest.
- [`bot.py`](../../bot.py) `get_current_defensive_rotation()` — the live logic.
