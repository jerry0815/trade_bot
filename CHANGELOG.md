# Changelog

All notable changes to this project are documented here.

---

## [2026-12-30] — V2.0 EMA/Vol rotation, de-leveraging indicator screen, and C+A2 2.5× synthesis

- **Docs**: added [`docs/v2-ema-vol-and-c-a2-research-2026-12.md`](docs/v2-ema-vol-and-c-a2-research-2026-12.md) and indexed it in `README.md` (`bot.py` unchanged):
  - **V2.0 (TQQQ EMA 5/15/30 + QQQ 20d vol rotation)**: validated across 1986–2026 synthetic history, 2010–2026 real ETFs (`TQQQ/QQQ/BIL`), ablations, and stationary bootstrap. At `Vol < 30%` (tax-exempt, ≤10 bps slippage), it lowers MaxDD (−52.9%) and max underwater (3.4y) vs `D+A2 3×`, and a 50/50 blend reaches 23.9% CAGR / −51.9% MDD — but ~14.4 switches/yr (up to 8/mo) and steep +1-day execution-delay decay (22.0% → 18.8%) make it unsuitable as a low-frequency manual default.
  - **Alternative de-leveraging indicators (negative finding)**: screened 8 indicator families (30+ rules: SMA50/100, VIX, vol-ratio, BAA10Y credit spread, overextension, momentum/RSI, cross-asset ratios, dynamic DD/vol gearing) on `C`; none beat static `C+A2 2.0× / 2.5×` over 40 years.
  - **`C+A2` 20-year pain & 2.5× conclusion**: documented 2007–2026 lived drawdowns (25 actions in 20y; 2026 −53.5% vs COVID −70.0%) and pre-tax/after-tax leverage comparison confirming **`C+A2 2.5×` (50% TQQQ + 50% QLD)** as the Kelly/CRRA sweet spot for low-frequency investors in both tax-exempt (22.4% vs 23.1% at 3×) and taxable (20.3% vs 20.8%) accounts.

## [2026-12-29] — Multi-dimensional risk dashboard, upgraded bootstrap, and data refresh

- **Risk metrics framework**: added reusable [`backtest/risk_metrics.py`](backtest/risk_metrics.py)
  (+ `tests/test_risk_metrics.py`) implementing the revised 4-dimension risk dashboard plus
  risk-reward utility metrics:
  1. Typical lived risk: rolling 1y/3y/5y/10y MDD & `DD vs Initial`, plus dual-view drawdowns
     (strict ATH underwater cycles paired with 13 named local crash/sideways regimes so multi-year
     underwater periods don't hide subsequent crashes like 2008 GFC).
  2. Pain-duration efficiency: Ulcer Index, raw UPI and Martin Ratio `(CAGR − Rf) / UI` using
     era-accurate cash yield, plus time-below-threshold (`≤ −20% / −30% / −50%`).
  3. Endurance: max underwater duration, rolling 5-year loss probability / P5 CAGR, and whipsaw
     years (calendar years with strategy < 0 while `^NDX 1×` > 0).
  4. Short-term shock: rolling 21-trading-day CVaR 5% & worst 21d (avoiding calendar-month split
     bias such as Feb–Mar 2020), calendar-month CVaR 5%, and extreme down-day counts (`< −10%`).
  5. Risk-reward utility: empirical CRRA Certainty Equivalent Return (`crra_cer_annual_pct`),
     Omega Ratio (`omega_ratio`), and monthly-rebalanced `blend_equity_curves`.
- **Risk dashboard script**: added `backtest/risk_dashboard.py` (+ `backtest/risk_dashboard_output.md`)
  covering live `D+A2 3×`, `C+A2 3×` (pre/after-tax), `2.5×`/`2×`/`1×` tiers, Buy & Hold benchmarks,
  era splits (`1986–2009`, `2003–2026`, `2010–2026`, `2020–2026`), trailing-stop parameter fragility,
  empirical Kelly/CRRA leverage frontier under historical vs constant 5% borrow rates, and 50/50 D/C blends.
- **Stop-loss alternatives screen (negative finding)**: added `backtest/stop_alternatives_screen.py`
  (+ `backtest/stop_alternatives_screen_output.md`) testing 15 lookahead-free stop alternatives
  (early peak/SMA50/EMA20 unlock, Chandelier ATR stops, cooldown gear-down 1×/1.5×). All early-unlock
  variants break down in the 2000 dead-cat bounce (−85% to −90% MaxDD); ATR and gear-down variants
  either over-trade or fail parameter-plateau checks. Zero-parameter 50/50 D/C blending and 2.5×/2×
  leverage sizing remain the robust alternatives.
- **Bootstrap upgrade**: updated `backtest/bootstrap_tail_risk.py` (+ `backtest/bootstrap_tail_risk_output.md`)
  from the legacy single-signal `SMATrendFollowing` config to the live production configs (`D+A2 3×`,
  `C+A2 3×` pre/after-tax, `D+A2 2×`) and added Ulcer Index & Max Underwater synthetic distributions.
- **Data**: refreshed `data/NDX.csv`, `data/GSPC.csv`, `data/VIX.csv` through `2026-12-28`
  (excluding partial `2026-12-29` intraday bars).
- **Docs**: added `docs/risk-dashboard-analysis-2026-12.md`; updated `docs/strategies/methodology.md`
  and `README.md` with the 4-dimension risk framework, Kelly/CRRA sizing, and stop-screen findings.
  Live `bot.py` unchanged.

## [2026-12-21] — Audit fixes, CI, and website data exporter

- **Website exporter**: added `scripts/export_site_data.py` (+ `tests/test_export_site_data.py`)
  and `.github/workflows/notify-site.yml` to export `tradebot.json` and `lowrisk.json` (now
  including `qqq1x` Table 7 and `stagedExit` A2 results, and aligning `singlePath` with the
  production `strat_backtest.py` engine).
- **Bot & CI fixes**:
  - Fixed `.github/workflows/daily_check.yaml` cron schedule from `30 0 * * 1-5` (which ran
    Sun–Thu US evening and skipped Friday's close) to `30 0 * * 2-6` (Tue–Sat UTC), reduced
    permissions to `contents: read`, converted CRLF to LF, and upgraded actions to Node 24 (`v7`).
  - Added `.github/workflows/ci.yml` to run `pytest -q` and verify `export_site_data.py`.
  - Hardened `bot.py`: display actual latest bar date instead of runner UTC wall-clock, replace
    stale `PRIMARY`/`SECONDARY` labels, add Discord webhook timeout + `raise_for_status()` +
    2,000-char chunking, and guard `sys.stdout.encoding`.
  - Fixed `_trailing_stop_status()` to return `cooldown_left` on the `"triggered"` day; updated
    `get_cached_data(refresh=True)` to retry via `_download_with_retry`, reject empty frames, and
    invalidate `SIGNAL_CACHE`.
  - Fixed `show_recent_signals.py` (`KeyError: 'ATR'`, updated to `StagedExitDualSignal`,
    return-spliced defensive series with `persist=False`).
- **Data**: refreshed `data/GSPC.csv`, `data/NDX.csv`, `data/VIX.csv` through `2026-12-18` and
  trimmed partial intraday `2026-12-21` bars from `VT.csv`, `EEM.csv`, `990100-USD-STRD.csv`.
- **Docs**: updated `README.md` for A2 staged exit (`C+A2` / `D+A2`) and aligned single-path
  headline figures; updated `options/README.md`, `docs/strategies/defensive-rotation.md`, and
  `docs/strategies/tax-treatment.md`.

## [2026-12-21] — Research: low-risk / high-Sharpe (unleveraged trend) screen

- **Added** `backtest/low_risk_screen.py` (+ `_output.md`) and data snapshots `data/VFINX.csv`,
  `data/VFITX.csv`, `data/VBMFX.csv`, `data/PRITX.csv`, `data/VGTSX.csv`, `data/FVX.csv`, plus the
  VT-splice inputs `data/990100-USD-STRD.csv`, `data/EEM.csv`, `data/VT.csv`. Screens unleveraged
  trend strategies in two families (global / US-focused), 1992–2026 with 2008+ out-of-sample,
  30% withholding on US income. No engine or bot changes.
- **Finding**: US pick = D signal → S&P 1×, out → momentum-gated intermediate Treasuries
  (9.4% / Sharpe 0.88 / MaxDD −14%; 2008+ 8.1% / 0.77 / −14%). Global pick = VT's own
  SMA200 ±2.5 ATR band, no stop, → gated Treasuries (8.8% / 0.82 / −17%; 2008+ 6.8% / 0.62 / −17%)
  vs VT B&H 7.8% / 0.51 / −57%. 50/50 US + global: Sharpe 0.92, MaxDD −14%. Trailing stops and
  dual rules on 1× VT fail out-of-sample (2008+ Sharpe 0.12–0.48).
- **Docs**: `docs/low-risk-sharpe-research-2026-12.md`; README strategy-docs row and a new README
  section "Low-Risk Variant — keep the signal, drop the leverage". Also adds
  `docs/fire-handoff/` (FIRE research handoff, committed earlier the same day).

## [2026-12-18] — Research: Sharpe-improvement screen

- **Added** `backtest/sharpe_improvement_screen.py` (+ `_output.md`) and data snapshots
  `data/VUSTX.csv`, `data/GC=F.csv`, `data/BAA10Y.csv`. Screens signal tweaks (VIX gate/gear,
  lookback ensembles, Baa-10y credit filter, stop sensitivity) and bond/gold diversification
  against production D, 1990–2026 + 10-yr rolling. No engine or bot changes.
- **Finding**: no signal tweak beats D (Sharpe 0.58–0.64 vs 0.64); the 8%/60d stop is a sharp
  optimum (6% or 10% materially worse). Momentum-gated long Treasuries while out + a 20% 2×
  Treasury slice: CAGR 22.2%, Sharpe 0.64 → 0.70 (10-yr avg 0.72 → 0.80), MaxDD −65% → −55%,
  2022 −34% → −23%. Un-gated bonds make 2022 worse (−51%).
- **Docs**: `docs/sharpe-improvement-research-2026-12.md`; README strategy-docs row.

## [2026-12-06] — Research: A2 staged-exit analysis

- **Added** `backtest/staged_exit_analysis.py` (+ `backtest/staged_exit_analysis_output.md`):
  C / C+A2 / D / D+A2 plus variants (A1 keep-1/2, keep×hold grid, B-class price-confirmed
  remainder, day-20-neutral N1–N3, staged entry) on YTD 2026, 10-yr rolling (368 windows),
  Sharpe 1990–now and trades/yr counted from every exposure change. Includes a lot-level
  (FIFO) tax re-simulation to bound the engine's untaxed-partial-sale bias. No engine changes.
- **Finding** (data through 2026-12-04): A2 lifts 10-yr avg C 26.27% → 27.24% after-tax and
  D 26.48% → 28.62% pre-tax; Sharpe C 0.67 → 0.69, D 0.64 → 0.67. Recommendation: taxable =
  C + A2, 401k = D + A2. Engine tax bias for A2 ≈ +0.1pp/yr (buy-backs are rare).
- **Bot**: daily report now runs taxable = C + A2 and 401k/IRA = D + A2 (`StagedExitDualSignal`),
  showing each account's A2 state for the next open (sell 2/3, hold 1/3 day k/20, buy back,
  sell the last 1/3 on day 20) and per-account signal duration (`0b389cf`).
- **Docs**: `docs/staged-exit-analysis-2026-12.md` (Traditional Chinese); README strategy-docs row.
- **Data** refreshed to 2026-12-04.

## [2026-08-21 to 2026-11-24] — Rolling 10y, data cache, dynamic leverage screens & live bot fixes

- **2026-11-24 (`d334a60`, `2b0c2e0`)**: live bot refreshes `^NDX`/`^GSPC`/`^VIX` every run,
  reports actions for the next open, and explains unconfirmed T+2 breaks.
- **2026-11-04 (`33aca11`)**: bumped `setup-python` to 3.12 for Ubuntu 26.04 runner.
- **2026-09-01 (`bc6e957`)**: added on-disk `data/` cache, `backtest/fetch_data.py`,
  `dca_contribution_analysis.py`, `loan_goal_analysis.py`, and `monthly_dca_comparison.py`.
- **2026-08-28 (`b72f80f`)**: added 10-year rolling window sweep (`backtest/rolling_window_sweep.py`).
- **2026-08-21 (`6a7fa47`)**: added dynamic 3-gear and vol-target leverage screens
  (`DynamicLeverageTrend`, `VolTargetLeverage`, both negative/neutral findings).

---

## [2026-08-19] — Feat: proxy-extended defensive-rotation backtest (finding downgraded)

Wires the defensive rotation into a longer backtest using validated proxies — which
**walks back the earlier optimistic short-window result**.

- **Added** `backtest/defensive_rotation_backtest.py`: splices each defensive ETF
  onto a longer-history proxy (TLT→VUSTX 1986 corr 0.98, GLD→gold-futures 2000 corr
  0.89, SHY→VFISX 1991 corr 0.81, KMLM→RYMTX 2007 corr **0.54**), validates it, and
  backtests out=rotation vs out=cash. Reproduce with
  `python -m backtest.defensive_rotation_backtest`.
- **Finding, corrected.** Over the longer windows (3-asset to 2000, 4-asset to 2007)
  the rotation adds a **modest return only** (~+3 to +6pp CAGR, +0.06–0.09 Sharpe).
  The drawdown / "dodged the 2022 bond crash" benefit **does not hold up** — max
  drawdown is ~neutral and 2008 was slightly *worse*; the −49%→−41% cut was a
  2022-specific effect of the *real* KMLM (unavailable pre-2020) and rests on a weak
  managed-futures proxy. So it is a small return sweetener, **not** a crisis hedge,
  and is kept as a live suggestion rather than a production default.
- `docs/strategies/defensive-rotation.md` and README updated to the sober conclusion.

---

## [2026-08-19] — Docs: quantify + document the defensive rotation (positive result)

The defensive rotation (`get_current_defensive_rotation` in `bot.py`: hold the
best 126-day-momentum of KMLM/TLT/GLD/SHY when out of TQQQ) was a **live display
feature never quantified** — the production backtest models "out" as cash.

- **First backtest of it**, during the ~30% of days the trend rule is out of TQQQ,
  best-momentum defensive vs cash: over 2005–2026 (TLT/GLD/SHY) rotation adds
  **+4.7pp CAGR / +0.09 Sharpe** at ~equal drawdown; over 2021–2026 (4-asset incl.
  KMLM) it adds **+10pp CAGR / +0.18 Sharpe and cuts drawdown −49% → −41%**, having
  rotated out of TLT before the 2022 bond crash. A **positive** result (contrast with
  the options overlay). Caveat: KMLM launched late 2020, so the 4-asset sample rests
  on essentially one out-period — promising, not proven.
- **Added** `docs/strategies/defensive-rotation.md`; README "How It Works" +
  strategy index updated. Notes that since the rotation is live-only (not in the
  rolling backtest), the headline strategy numbers *understate* the full system.

---

## [2026-08-19] — Docs: research retrospective; remove the options live monitor

- **Added** `docs/research-retrospective-2026-08.md` — a consolidated record of the
  options-overlay and trend-optimization research: what was tried (covered calls,
  two-sided engine, hedge, collar, put-only; EMA and volatility-targeted sizing),
  the two backtesting bugs found (sleeve lookahead, strike-pricing vol mismatch),
  the uniformly negative/neutral results, and the lessons. Bottom line: nothing beat
  the bare production trend rule; the strategy is near its practical optimum and
  leverage is the only structural drawdown dial.
- **Removed the options live bot.** Since the overlay is not worth executing, deleted
  `options/live_monitor.py`, `.github/workflows/options_monitor.yaml` (Collar Overlay
  Monitor), `options/collar_position.example.json`, and `tests/test_live_monitor.py`.
  The `options/` research engine is retained as a documented negative finding.
  `options/README.md`, README, and the strategy docs updated. 66 tests green.
  (To fully stop the live workflow, push to `main` and delete the
  `OPTIONS_DISCORD_WEBHOOK` repo secret.)

---

## [2026-08-18] — Fix: options-overlay strike-pricing bug → negative result (overlay dropped)

Fixes the second of two backtesting bugs and reverses the options-overlay
conclusion to negative.

### Fixed: strike selection at the pricing vol (`overlay_backtest.py`)
- Every position builder chose its strike at the *base* vol but priced/marked the
  leg at the *skew-adjusted* vol. For a bought option that is a free lunch — the
  "15Δ" put was struck closer to spot (more protective) *and* marked at inflated
  vol. The tell: raising the put skew (making puts *more expensive*) *improved* a
  put-*buying* strategy. Each strike is now selected at the same skew-adjusted vol
  it is priced at. Regression test `test_option_strike_selected_at_its_pricing_vol`.

### Conclusion reversed: no overlay beats the bare trend rule
- Corrected, over 1990–2026 on both the single-signal and production (dual-signal +
  trailing-stop) sleeves, at every strike: Calmar of bare Trend (0.35 / 0.47)
  exceeds every overlay — covered calls 0.16–0.18, put-only 0.06–0.14, **collar
  net-negative (~−0.02, with drawdowns deeper than doing nothing)**. Same ordering
  in the 2018–2026 benchmark.
- The earlier "collar wins" write-ups (this session, all local) were a pricing
  artifact from this bug plus the T+1 lookahead fixed earlier. **The options overlay
  is dropped as an execution candidate**; kept as a documented negative finding.
- Strategy doc, extended doc, benchmark caveat, README, and `options/README.md`
  rewritten to the negative conclusion. Live-chain snapshot validated the core
  pricing (real ATM TQQQ IV ≈ 2.53× VXN vs model 2.50×). 72 tests green.

---

## [2026-08-18] — Feat: protective-put model; optimize the overlay (put-only vs collar)

Since covered calls alone hurt, the natural optimization is to drop the collar's
short call and keep only the protective put.

- Added `model="protective_put"` (Model 7): a long ~15Δ put only, rolled like the
  collar. Tests `test_protective_put_is_one_long_put_no_call`,
  `test_protective_put_model_runs_and_trades`. 71 tests green.
- **Finding (Table 13, on the production sleeve, 1990–2026):** put-only beats the
  collar at the central vol estimate — Calmar 0.65 vs 0.60, Sharpe 0.83 vs 0.73,
  and it keeps the upside (CAGR 34% vs 25%) with one leg instead of two. **But it is
  fragile:** a plain long put is a bought-vol bet — Calmar 0.90 at 2.0× VXN but 0.46
  (below plain Trend's 0.47) at 3.0×. The collar is vol-robust (0.52–0.62 across the
  range) because it self-finances. So put-only needs conviction that puts are fairly
  priced; the collar is the safer structure. Either way the overlay's edge over the
  bare trend rule is modest (~0.1–0.15 Calmar) and monthly-cadence-dependent
  (quarterly rolling drops it back to ~Trend).

---

## [2026-08-18] — Feat: run the overlay on the production trend rule (collar transfers)

Wires the production allocation into the overlay engine to answer whether the
collar helps the rule the live bot actually runs (not just the overlay's simpler
single-signal sleeve).

- `OverlayConfig.external_weight`: an optional daily 0..1 equity-weight series that
  overrides the internal 3-state regime; option decisions treat weight>0 as
  in-position (overlay active), 0 as cash. Test `test_external_weight_overrides_sleeve`.
- `options/production_sleeve.py`: `production_weight()` builds the production
  allocation — `DualSignalAgreement` (^NDX+^GSPC dual-signal, SMA200 ± 2.5·ATR) plus
  the 8%/60d ^GSPC trailing stop, reusing `DualSignalAgreement._apply_trailing_stop`
  so the stop matches the live bot exactly.
- **Finding (Table 12):** the production rule is stronger than the overlay's
  single-signal sleeve (Calmar 0.52 vs 0.37), **and the collar still improves it** —
  Sharpe 0.71→0.76, Calmar 0.52→0.61, max drawdown −60%→−42% (2008 −30%→−17%), for
  ~5pp less CAGR. Covered calls still hurt (0.34). So the collar's benefit is not an
  artifact of a weak baseline; it helps the rule `bot.py` runs. 69 tests green.

---

## [2026-08-18] — Fix: T+1 execution in the overlay engine (remove lookahead)

The options-overlay backtester sized each day's return with *that day's* close — a
1-day lookahead that inflated every trend-based CAGR ~4× (e.g. Trend 88% → 22%).
The equity sleeve now applies the **prior day's** weight to today's return
(next-day / T+1 execution), matching the production engine. Options were unaffected
(opening is NAV-neutral). Fix in `run()` and `_run_taxable()`; regression test
`test_trend_sleeve_has_no_lookahead`.

- **Full re-validation.** All overlay numbers regenerated at realistic levels, now
  in the same ~20% CAGR / deep-drawdown range as the production dual-signal rolling
  tables (a check the fix landed). Benchmark, extended (1990–2026), and strategy
  docs updated; the earlier inflated Calmars (2.8–4.4) are replaced by realistic
  ones (~0.2–0.45).
- **Conclusion holds, magnitude shrinks.** The collar is still the best overlay —
  shallowest drawdowns and best worst-case, the only one beating Buy & Hold long
  term — but it is a *modest tail-risk reducer*, not a return engine. Covered calls
  are the worst overlay (cap upside, no tail protection). Added caveat that the
  overlay's naive single-signal trend sleeve is weaker than `bot.py`, so the result
  does not automatically transfer.
- **Added `options/rolling_benchmark.py`** — 26-year rolling harness matching the
  repo's methodology (Avg/Med/Worst CAGR + Worst DD), so overlay results are
  directly comparable. Offline tests for its window/format logic. 68 tests green.

---

## [2026-08-18] — Feat: collar position-state tracking in the live monitor

Makes the daily collar alert speak to the position you actually hold, not just the
generic signal — the maintenance layer.

- `live_monitor.py` reads a recorded collar from `options/collar_position.json`
  (or `COLLAR_POSITION_FILE`) and adds a **YOUR OPEN COLLAR** block: a roll
  countdown while healthy, **ROLL NOW** at ≤21 DTE, **close both legs** on a bear
  signal, and an **expired** notice past expiry. Stateless/no-file behavior is
  unchanged (it prompts you to record a position once placed).
- New pure functions `load_position()` / `position_maintenance_lines()`, an
  example file `options/collar_position.example.json`, and 3 tests (65 green).
  Maintenance workflow documented in `options/README.md`.

---

## [2026-08-18] — Docs: extend options backtest to 1990; correct dot-com finding

Extends the reconstructed-TQQQ backtest left to **1990** (the `^VIX` inception that
bounds the pricing-vol proxy) and, in doing so, corrects a measurement error and a
conclusion.

- **Corrected the dot-com drawdown.** The earlier 2001-start extended run began
  *after* the March-2000 crash, so its "DD dot-com" (−20.7%) measured only the slow
  2001–2002 grind and understated the crash. Measured from the March-2000 peak, the
  fast April-2000 crash is the true worst case (Trend −54%).
- **Conclusion changed: covered calls are no longer a runner-up.** Against the fast
  April-2000 crash a premium cushion is worthless — covered calls draw down −55%
  (Calmar 1.42, *below* Trend's 1.65) and the two-sided engine −74% (1.21). **Only
  the collar's protective put survives** (−26%/−20%), making it the *only* overlay
  that beats plain Trend over the full 1990–2026 history (Calmar 3.1–3.6). Covered
  calls only led over the crash-light 2018–2026 / 2001-start windows.
- **Docs made consistent:** the strategy doc (`docs/strategies/options-overlay.md`)
  now carries a single merged 1990–2026 table with Sharpe; the extended doc
  (`docs/options-overlay-extended-2001.md`) is rewritten to 1990–2026 with the fix;
  the 2018–2026 benchmark and README carry a crash-light-window caveat pointing to
  the full-history result. No code logic changed (reconstruction already supported
  the `^VIX` fallback); documentation + a generated-report caveat only.

---

## [2026-08-18] — Docs: options-overlay strategy doc (collar results)

Adds `docs/strategies/options-overlay.md` in the per-strategy house style,
presenting the options-overlay backtest results: the 2018–2026 benchmark
(Table 10) and the reconstructed-TQQQ stress test to 2001 (Table 11, dot-com +
2008). Conclusion: a **collar** (sell ~20Δ call + buy ~15Δ put on the TQQQ held)
beats plain Trend on risk-adjusted return (Calmar ~4.2 vs 2.82) by cutting
drawdown, vol-robust; the two-sided premium-selling engine was rejected.
Updates the README options blurb and the strategy index (both described the old
two-sided matrix) to point at the new doc. Documentation only; links to the
existing dated finding docs, no numbers changed.

---

## [2026-08-18] — Docs: README split into per-strategy docs

Documentation-only restructure. No code, backtest scripts, or numbers changed —
every result table and narrative block was relocated verbatim.

### Changed
- **README.md** slimmed from ~354 lines / 9 embedded tables to a lean overview:
  condensed 3-layer *How It Works* (each layer links to its strategy doc), the
  experimental options-overlay blurb retained as a short section, condensed
  *Backtesting Methodology*, a new **Final Decision** table (the bot's
  recommended config vs Buy & Hold), and a one-line-result index linking to the
  strategy docs. The Changelog/Theory/Architecture/Getting-Started/Disclaimer
  sections are unchanged.

### New: `docs/strategies/` per-feature docs
- `methodology.md` — backtest engine + drawdown-metric definitions.
- `core-trend-signal.md` — SMA 200 + ATR (Layer 1) + Tables 1–3.
- `dual-signal-agreement.md` — noise filter (Layer 2) + Table 4.
- `trailing-stop.md` — crash protection (Layer 3) + Table 5.
- `velocity-stop.md` — Table 6.
- `qqq-1x.md` — Table 7.
- `tax-treatment.md` — Table 8.
- `global-equities.md` — Table 9 (MSCI World + EM → VT splice).
- Each doc holds its feature's mechanics + full table(s) + narrative and links
  down to the existing dated finding docs, which are untouched. Every table now
  lives in exactly one strategy doc. The experimental options overlay keeps
  `options/README.md` as its doc (linked from the README, no new wrapper).
- Design spec: `docs/superpowers/specs/2026-08-18-readme-strategy-docs-split-design.md`.

---

## [2026-08-17] — Feat: collar live monitor (the execution hook)

Branch `claude/dynamic-options-overlay-tqqq-hlsp5c`. Points the daily monitor at
the backtest's winning model so the research becomes an actionable daily alert.

### Changed: `options/live_monitor.py` now emits the collar (alert-only)
- Replaces the old two-sided-matrix signal (covered call / CSP / bull-put spread —
  the structures the research rejected) with the **collar**: sell ~20Δ call + buy
  ~15Δ put (~30 DTE) on the TQQQ held, in the bull/transition regimes; close both
  legs and hold cash in a bear (never sell puts).
- Model-guidance strikes are priced at TQQQ's realistic vol (`^VXN × 2.5`), with a
  best-effort look at the **live option chain** (nearest ~30-DTE expiry, actual
  ~20Δ call / ~15Δ put bid/ask) that degrades gracefully when unreachable.
- Strictly alert-only — a human confirms and places the trades; carries a
  not-investment-advice line. Tests: `test_live_monitor.py` (2). 61 green.
- Workflow renamed to "Collar Overlay Monitor"; still posts via the
  `DISCORD_WEBHOOK` repo secret (set it in repo settings — not in the YAML).

---

## [2026-08-17] — Add: reconstructed-TQQQ backtest to 2001 (dot-com + 2008)

Branch `claude/dynamic-options-overlay-tqqq-hlsp5c`. Real TQQQ starts 2010, so the
primary benchmark never saw a prolonged bear. Extend the test through the dot-com
crash and 2008 on a reconstructed series.

### Added: `options/reconstruct_tqqq.py`
- Rebuilds synthetic TQQQ from `^NDX` (history to 1985): `3 × r_NDX − (0.95%
  expense + 2 × short_rate)/252 + α`, with `α` (1.26%/yr) calibrated to real TQQQ
  over 2010–2026. Validated at **~0.999** daily-return correlation. Pricing vol
  uses `^VXN` (from 2001), `^VIX × 1.15` before. `prepare_extended_data()` returns
  the strategy-ready frame. Offline tests for the reconstruction math (59 green).
- Report: `docs/options-overlay-extended-2001.md`.

### Findings (2001–2026)
- **Trend-following is what makes leveraged Nasdaq survivable:** Buy & Hold 3× TQQQ
  draws down **−98.6%** (dot-com −96.9%, 2008 −95.0%); the SMA200 cash-rotation
  cuts that to −33%. Options are a second-order refinement.
- **The collar's edge holds across four bears and is largest in the worst ones**
  (2008 drawdown −12% vs Trend −25%). Ranking preserved: Collar > CC > Trend > B&H.
- **A fast crash hurts a trend-follower more than a slow bear:** every trend-based
  model's *overall* MaxDD is the 2020 COVID crash (fast, un-trackable by a 200-day
  average), not dot-com/2008 (slow, rotated out early) — which is why the overall
  MaxDD matches the 2018–2026 benchmark. The new data is exercised by the crash-
  window columns, not the headline MaxDD.
- Caveat: pre-2010 TQQQ is reconstructed (not real); ignore absolute ending
  dollars (frictionless 25-yr compounding); single path.

---

## [2026-08-17] — Feat: collar model beats the covered call (self-financing hedge)

Branch `claude/dynamic-options-overlay-tqqq-hlsp5c`. Searched past the pure
sell-call family for something that beats Covered Calls (Calmar 3.39).

### Added: `collar` model (Model 6) (`overlay_backtest.py`)
- Short ~20Δ overwrite call **+** long ~15Δ protective put on the same equity,
  rolled in the bull/transition regimes. The call premium finances the put, so it
  caps the top and cuts the tail for little net cost. New `collar_*` config knobs.
  Tests: `test_collar_builds_short_call_plus_long_put`, `test_collar_model_runs_and_trades`.
- **Finding: the collar beats both Trend and Covered Calls, and the edge is robust
  to the vol assumption.** At 2.5× vol: Calmar ~4.2 (P.15) to 4.4 (P.20) vs Covered
  Calls 3.39 vs Trend 2.82; MDD −22% vs −27% vs −33%; Sharpe ~2.25 vs 1.75 vs 1.59.
  The cheap-put variant (P.10) is a near-strict improvement — *higher* CAGR than
  both **and** lower drawdown, because the put's 2020/2022 crash payoffs more than
  finance it.
- **Why it survives the vol test that killed the standalone hedge:** a collar is
  self-financing — call and put are priced off the same vol, so their vol
  sensitivities largely cancel; and the drawdown reduction is *mechanical*
  (strike-based), not vol-dependent. Calmar stays ~4.1–4.8 across 2.0–3.0× vol
  (vs the lone put hedge, whose "win" existed only at the mispriced 1× VXN).
- Caveat: the edge leans on crashes actually happening (this window had two); in a
  crash-free regime the put bleeds and the advantage shrinks toward the covered
  call. Put skew is a fixed 1.2× offset, not a fitted surface. Single price path.

---

## [2026-08-17] — Add: taxable-account model for the covered-call overlay

Branch `claude/dynamic-options-overlay-tqqq-hlsp5c`. Promotes covered calls
(Model 3, 0.20Δ — a delta sweep confirmed 0.20 is already the Calmar-optimal
strike at 2.5× vol) and stress-tests it in a taxable account.

### Added: two-bucket taxable simulation (`overlay_backtest.py`)
- `OverlayConfig.taxable` / `tax_rate` switch the engine to an equity+cash book
  with real cost-basis tracking. It trades only on regime changes (not the daily
  reweight), realizes gains on equity sales and option closes, and taxes net
  short-term gains once a year with loss carry-forward. New `Taxes Paid ($)` KPI.
  Tests: `test_taxable_zero_rate_matches_pretax_and_pays_no_tax`,
  `test_taxable_positive_rate_drags_return_and_collects_tax`,
  `test_taxable_buy_hold_defers_all_gains`. 54 tests green.
- **Finding:** short-term taxes dominate — at 35% both Trend and Covered Calls
  lose ~65% of terminal wealth (Trend $2.95M→$945k, CC $2.61M→$853k). Covered
  Calls keeps its risk-adjusted edge after tax (Calmar 2.20 vs Trend 2.04 @35%;
  holds at 24/37% too) and pays slightly less tax (its net option loss shields
  gains), but ends with ~10% less after-tax wealth — the same smoother-ride-for-
  less-money trade, now with a real dollar cost. The edge is cleanest in a
  tax-advantaged account.
- Caveat: single blended short-term rate; qualified-covered-call / straddle /
  wash-sale rules and state specifics are not modeled. Not tax advice.

---

## [2026-08-17] — Fix: price TQQQ options at realistic vol; covered calls beat trend

Branch `claude/dynamic-options-overlay-tqqq-hlsp5c`. Continues the optimization
search: can any overlay beat the plain Trend model (Model 2, Calmar 2.82)?

### Fixed: pricing vol — `^VXN × 2.5`, not raw `^VXN` (`overlay_backtest.py`)
- `^VXN` is the *1×* Nasdaq-100 vol index, but the options are on *3×* TQQQ,
  whose realized vol ran ~2.5× VXN over 2018–2026 (measured: median 2.51×, mean
  2.58×). Pricing off raw VXN underpriced every option ~2.5× and **inverted the
  strategy ranking** — it made *buying* options look like free money and *selling*
  them look terrible. New `OverlayConfig.pricing_iv_mult` (default 2.5) lifts the
  pricing/strike-selection vol to TQQQ's real level; IV-Rank gating stays on raw
  VXN (scale-invariant). Test: `test_pricing_iv_mult_raises_option_prices`.
- **This supersedes the previous run's headline.** At the corrected vol the
  ranking flips: **Model 3 (covered calls) now beats Trend** — Calmar 3.39 vs
  2.82, Sharpe 1.75 vs 1.59, MDD −27% vs −33%, at essentially unchanged CAGR
  (92.9% vs 93.8%). The two-sided Model 4 stays worse (Calmar 2.23; its short-put
  structures add left-tail risk, MDD −44%).

### Added: `hedge_only` research model (Model 5) (`overlay_backtest.py`)
- A long put-debit spread held as **insurance** in bull/transition (rolled near
  expiry, profit-taken on a crash, and — unlike the dynamic model's debit *trade*
  — never sold into a vol spike or stopped out). New `hedge_*` config knobs.
- **Finding: buying protection does *not* beat Trend** at realistic vol — it trims
  crash-window drawdowns slightly but bleeds enough premium to net a lower Calmar
  (~2.7). Its apparent win only existed at the mispriced 1× VXN. Tests:
  `test_hedge_only_trades_only_put_debit_spreads`, `..._max_ivr_gate_blocks_opens`.

### Changed
- Benchmark report and README now regenerate with the pricing-vol assumption
  stated prominently, and the corrected 4-model table + finding.

---

## [2026-08-17] — Fix: options-overlay accounting + first real benchmark

Branch `claude/dynamic-options-overlay-tqqq-hlsp5c`. Continues the overlay work
from an environment with live Yahoo Finance access: ran the first **real**
(non-synthetic) benchmark, and fixed an accounting flaw the real data exposed.

### Fixed: realized option P&L now compounds into the book (`overlay_backtest.py`)
- Previously NAV was `equity_value + realized_option_pnl + unrealized_option_pnl`
  with the equity sleeve compounding **independently** of option P&L ("linear,
  not reinvested"). On the real melt-up, cumulative covered-call losses reached
  ~$2.4M — the same magnitude as the whole book — so the sleeve compounded on
  capital that, in a real account, would have been paid out to cover those
  losses. The resulting NAV (a difference of two large, independently-moving
  numbers) produced distorted drawdowns (Model 3 showed **−94%** MDD on a sleeve
  whose own MDD is −33%).
- Now realized option P&L is **settled into `sleeve_value`** on each close, so it
  compounds thereafter and contract sizing scales off the true book. Models 1–2
  (no options) are unchanged; Models 3–4 drawdowns are now economically sensible
  (Model 3 MDD −30%, Model 4 −71%).
- Added a `Total Option P&L ($)` KPI (raw, un-compounded option total).
- Regression tests: `test_realized_option_pnl_compounds_into_equity_base`,
  `test_no_option_models_unaffected_by_reinvestment`.

### Fixed: UTF-8 report encoding (`run_benchmark.py`)
- `--out` wrote with the platform default codepage, corrupting em-dashes on
  Windows (`Model 1 �`). Now writes UTF-8 explicitly.

### Added: first real benchmark (`docs/options-overlay-benchmark.md`)
- 4-model KPI table over 2018-01-02 .. 2026-08-14 on real TQQQ + ^VXN, plus a
  standing "How to read this" / modeling-caveats block generated with the table.
- **Headline finding:** the options overlay does **not** improve on the plain
  SMA+ATR trend model in this window — Model 2 (no options) leads on Sharpe
  (1.59), Sortino (1.96), Calmar (2.82) and ending value; the overlay caps the
  melt-up more than it cushions drawdowns.

---

## [2026-08-17] — Feat: dynamic two-sided options overlay

Branch `claude/dynamic-options-overlay-tqqq-hlsp5c`. Adds a regime-adaptive,
Greek-governed options engine on top of the SMA+ATR trend system, as a new
self-contained `options/` package (see `options/README.md`).

### Added: `options/` package
- **`greeks.py`** — Black-Scholes pricing and a skew-adjusted delta→strike solver
  (+20% put / −5% call empirical vertical skew).
- **`iv_loader.py`** — ^VXN ingestion → rolling 252-day IV-Rank; the math core
  (`compute_iv_rank`) is pure and offline-testable.
- **`regime.py`** — two-tier state machine (price trend × IV-Rank) mapping each
  day to an equity allocation (100% TQQQ / 50-50 / 100% SGOV) and an option
  structure (put-debit hedge, covered call, bull-put spread, or cash-secured put).
- **`position_sizer.py`** — integer-contract sizing plus the collateral
  guardrails (zero naked calls; 100% cash-secured puts).
- **`overlay_backtest.py`** — event-driven simulator with per-leg mark-to-market,
  50%-profit / 21-DTE / stop-loss exits, and the bear-signal covered-call
  buy-to-close-before-liquidation linkage. Runs the four benchmark models.
- **`run_benchmark.py`** — CLI producing the 4-model KPI comparison table.
- **`live_monitor.py`** — daily scanner: today's regime + target strikes, with an
  optional Discord webhook (mirrors `bot.py`).
- **`_net.py`** — proxy-aware, retrying yfinance download helper (handles sandbox
  MITM proxies that reject curl_cffi's browser-TLS impersonation).

### Deviation from the handoff plan
- Implemented on the repo's existing vectorized engine conventions instead of
  introducing Backtrader — the overlay reuses the indicator model and adds an
  event loop only for option state, avoiding a duplicate parallel system.

### Notes
- Adds `numpy` and `scipy` to `requirements.txt` (Black-Scholes).
- Options are cash-settled at intrinsic on expiry; fills/bid-ask/assignment are
  not modelled — results are strategy-comparison signal, not tradeable P&L.
- Unit tests: `tests/test_greeks.py`, `test_regime.py`, `test_position_sizer.py`,
  `test_iv_loader.py`, `test_overlay_backtest.py`.

---

## [2026-08-14] — Improve: EM sleeve in the Table 9 VT reconstruction

Branch `claude/table-based-on-vt-ny1xb0`. Closes the largest composition gap
between the Table 9 proxy and real VT by adding an **emerging-markets sleeve**.

### Changed: Table 9 proxy is now MSCI World **+ EM** (`generate_vt_table.py`)
- The pre-2008 proxy blends MSCI World with an EM sleeve (`EEM`) at a market-cap
  weight that ramps 0% → ~12% (`EM_WEIGHT_BY_YEAR`); EEM's history starts 2003,
  so the sleeve is 0 before then (EM was ~1% of world market cap in the late
  1980s — a small omission). The blended close-to-close path drives a synthetic
  series whose O/H/L are reconstructed from MSCI World's intraday ratios, so
  ATR/next-open execution stay intact; one constant scales it onto real VT.
- **Effect on Table 9:** every cell rises ~0.2–1.0pp vs the World-only version,
  because the only EM-active proxy years (2003–2008) were an EM boom a true
  global investor would have captured. Strategy ranking is unchanged (EMA 50/200
  still leads at every tier); drawdowns are essentially unchanged (the worst
  windows are driven by the pre-2003, EM-free era).
- **Tracking vs real VT improves** (`validate_vt_reconstruction.py`,
  `docs/vt-reconstruction-validation-2026-08-12.md`): daily corr 0.940 → 0.954,
  monthly R² 0.973 → 0.983, CAGR gap +0.32% → −0.12%/yr, mean annual gap
  2.1pp → 0.8pp, cumulative gap +18pp → −7pp over 2008–2026. The remaining bias
  is the omission of global small caps (no long history available).

---

## [2026-08-12] — Feature: Global-Equities Table (MSCI World → VT splice)

Branch `claude/table-based-on-vt-ny1xb0`. Adds a global-equity counterpart to
the US-centric strategy-comparison tables. Purely additive — no engine changes
and no previously published number is altered (the existing Table 2 reproduces
bit-for-bit through the new data path).

### New: README **Table 9** — Global Equities (MSCI World → VT splice)
- Same strategy set, leverage tiers, and 26-year rolling window as Table 2,
  applied to a global-equity base. Because the Vanguard Total World Stock ETF
  (VT) only began trading in mid-2008, the series is **reconstructed** by
  return-splicing the MSCI World price index (`^990100-USD-STRD`, daily back to
  1985) onto real VT bars from 2008-07 on. The pre-2008 segment is scaled by a
  single constant so it joins VT's price level continuously, preserving the
  proxy's daily returns exactly.
- New `backtest/generate_vt_table.py` builds the splice and emits the table
  (writes `backtest/vt_table_output.md`), following the same "numbers machine-
  generated, prose human-curated" convention as `generate_readme_tables.py`.
- **Finding:** EMA 50/200 leads SMA 200 (ATR x2.5) on every metric at every
  leverage tier on the global base — the same ordering Table 2 shows on the
  S&P 500 signal, so the EMA-over-SMA read is consistent across a US and a
  global base. Return *levels* are much lower than the US tables (global
  developed equities trailed US large-cap tech over 1985–2026).
- **Caveats (documented inline in the table):** for the 1985–2000 window start
  dates most of each window is the MSCI World *proxy*, not real VT; MSCI World
  is developed-markets only (VT also holds emerging + small caps); the proxy's
  early flat (High==Low) bars understate the SMA-ATR buffer; price return only
  (ex-dividend), matching Tables 1–3.

### New: reconstruction validation (`backtest/validate_vt_reconstruction.py`)
- Validates the choice of MSCI World for the pre-2008 splice segment against an
  explicit **dynamic market-cap reconstruction** — an annually re-weighted
  blend of S&P 500 (US) + MSCI EAFE ETF (EFA, USD) — and against real VT.
- **Findings** (`docs/vt-reconstruction-validation-2026-08-12.md`): MSCI World
  tracks real VT at 0.94 daily-return correlation (+18pp cumulative over
  2008–2026, from omitting emerging markets); the explicit dynamic US+EAFE
  blend tracks real VT at 0.97; a **US-only** assumption overstates VT by
  **+278pp**, confirming MSCI World is genuinely capturing the time-varying
  US/international split (~30% US at Japan's 1989 peak → ~70% today), not a
  static weight. The literal S&P 500 + MSCI EAFE blend can't reach 1985 — the
  MSCI EAFE index has no Yahoo history and FX is unavailable before ~2003 —
  which is why MSCI World carries the deep past.

---

## [2026-08-07] — Feature: Velocity Stop, QQQ 1x & Taxable Tables, DD-vs-Initial Metric

Branch `feat/further-strategy-tests`. Three new research capabilities plus a
new drawdown metric and two label fixes. All engine additions are additive —
the existing peak-based trailing stop (`_apply_trailing_stop`) and every
previously published number are unchanged.

### New: Fixed-window ("velocity") trailing stop (`strat_backtest.py`)
- `BaseStrategy._apply_velocity_stop`: exits on a `velocity_stop_pct` drop
  within a trailing `velocity_stop_window` days, in two modes —
  `rolling_max` (drop below the window's rolling high) and `point_to_point`
  (drop vs the close `window` days ago). Lookahead-free (decides on
  `close[i-1]` and earlier), with the same cooldown/precedence semantics as
  the peak stop; the two stops are mutually exclusive per run. New params on
  `SMATrendFollowing` and `DualSignalAgreement`. Unit-tested in
  `tests/test_velocity_stop.py`.
- New `backtest/velocity_stop_sweep.py`: 72-variant selection sweep
  (mode × window{20,30,60} × pct{6,8,10,12}% × cooldown{20,40,60}) plus a
  rolling evaluation of the winners. Selected `rolling_max` 6%/60d/60d and
  `point_to_point` 6%/30d/60d.
- New **README Table 6** + `docs/velocity-stop-2026-08-06.md`.
- **Finding:** the velocity stop delivers equal-or-better crash protection
  than the peak stop (rolling_max cut the dot-com event to -6.45%) but with
  **worse rolling returns** (~18-22% Avg TWR vs the peak stop's 24.6%) and
  **more** trades (21-30 vs 18) — it is *more* conservative, not a
  whipsaw-reducer. On the crash-event lens it did **not** leak on slow bears
  (dot-com/2022), contrary to the a-priori hypothesis.

### New: QQQ (1x) strategy comparison — README Table 7
- New `backtest/qqq_strategy_sweep.py` runs every Table-4 setup at 1x with
  QQQ's 0.20% expense ratio; `docs/qqq-1x-comparison-2026-08-06.md`.
- **Finding:** README Table 1's 1x tier already used QQQ's expense, so the
  NDX-own[T+2] (13.89%) and Buy&Hold (11.65%) rows reproduce Table 1
  exactly (a wiring validation); the new 1x data is the dual-signal
  (14.69%, best) and trailing-stop rows.

### New: Taxable-account comparison — README Table 8
- New `backtest/taxable_account_comparison.py` runs the key setups through
  the rolling suite twice (pre-tax and after-tax, engine defaults 25%
  short / 15% long); `docs/taxable-account-2026-08-06.md`. Reports the full
  rolling distribution (after-tax Avg / Med / Worst TWR).
- **Finding:** after tax the peak stop's return advantage disappears
  (dual+stop 24.59% -> 19.82% after-tax, below dual-no-stop's 23.61%);
  tax drag is ~2x larger for the stopped setups (higher turnover realizes
  short-term gains). The stop's value in a taxable account is drawdown
  reduction and a higher worst-case floor, not average return.

### New: "Worst DD vs Initial" drawdown metric
- `Backtester` now exposes `max_dd_vs_initial` (lowest equity relative to
  the starting fund); `RollingBacktester` records it per window and
  `summarize_rolling_results` surfaces **Worst DD vs Initial**. Added as a
  column to README **Tables 4, 6, and 8**; the Backtesting Methodology
  section defines it vs the existing peak-to-trough **Worst DD**. Additive
  only — existing drawdown numbers unchanged.
- **Finding:** the gap between the two metrics separates gains-given-back
  from principal-lost. The peak stop's -64.78% peak-to-trough is only
  -54.75% vs initial capital; the velocity rolling_max variant posts the
  shallowest loss-on-principal of all (-47.5%).

### Table 5 (crash-event drawdown)
- Added velocity-stop rows E/F to `backtest/crash_event_drawdown.py` and
  README Table 5, contrasting peak vs both velocity modes across the five
  crashes.

### New: Tax-aware dual recommendation in the daily report (`bot.py`)
- The Discord report's **RECOMMENDED ACTION** now shows two verdicts: a
  tax-advantaged-account action (dual-signal + trailing stop, unchanged
  config D) and a taxable-account action (the same dual-signal agreement
  **without** the trailing stop). Motivated by the Table 8 finding that the
  stop's extra turnover is a net-negative return trade after tax — a taxable
  account is better off skipping it. Adds a `strategy_d_notax` instance and a
  `strategy_d_notax` parameter to `generate_market_report`.

### Fixes
- README **Table 4 & 5 headers**: "3x TQQQ" -> "3x ^NDX (TQQQ)" (TQQQ is
  already a 3x ETF, so "3x TQQQ" implied 9x).

### Docs
- Design spec and implementation plan under `docs/superpowers/`.

---

## [2026-07-28] — Feature: Dual-Signal Agreement Strategy, Replaces Table 4

### New Feature: `DualSignalAgreement` Strategy (`strat_backtest.py`)
- New `BaseStrategy` subclass: computes ^NDX and ^GSPC's SMA+ATR trend
  signals independently and only flips position when both agree (both
  bullish -> long, both bearish -> cash); disagreement or either signal
  sitting in its own neutral zone holds the prior state. Supports the same
  opt-in `t2_confirmation` parameter as the other strategies.
- New script `backtest/compare_signal_hybrid.py` compares NDX-own signal,
  S&P 500 signal, and the dual-signal hybrid, each with T+2 off/on, at the
  strategy's default ATR (2.5) and 3x leverage, using the same rolling
  26-year-window methodology as Tables 1-3.

### Table 4 Replaced: Signal Source Comparison (`README.md`)
- The previous Table 4 (44-variant ATR x signal x T+2 sweep across SMA and
  EMA, with a mechanically-computed "Best Practice" pick) has been fully
  replaced with the new signal-source comparison above. The prior sweep's
  full data (20 SMA rows, 24 EMA rows, and its three analytical findings on
  ATR-vs-EMA, signal-source robustness, and T+2 behavior) remains available
  in this file's git history if needed — see the `[2026-07-28] — Feature:
  Signal & Parameter Sweep + Published Table 4` entry that previously
  occupied this changelog position.
- **Finding:** the dual-signal agreement hybrid (T+2 off) outperforms both
  single-signal setups on every return metric (25.81% Avg TWR vs. 23.53%/
  23.56%) with the fewest trades (9 vs. 12-15). Adding T+2 on top of the
  hybrid makes it worse (25.81% -> 24.16% Avg TWR) — the two mechanisms
  appear to filter the same noise redundantly rather than compounding.

---

## [2026-07-28] — Feature: Signal & Parameter Sweep + Published Table 4

### New Feature: `EMACrossover` ATR Buffer & T+2 Confirmation (`strat_backtest.py`)
- Added opt-in `atr_multiplier` and `t2_confirmation` parameters to `EMACrossover`, mirroring the options
  `SMATrendFollowing` already had. Both default to off (`atr_multiplier=None`, `t2_confirmation=False`),
  so existing `EMACrossover()` callers — including Tables 1-3's default rows and `bot.py` — are unaffected.
  When `atr_multiplier` is set, EMA crossovers must clear an ATR-scaled dead-zone around the crossover
  point before a state change fires; `t2_confirmation` behaves identically to `SMATrendFollowing`'s.

### Refactor: Shared Rolling-Backtest Helpers (`strat_backtest.py`)
- Extracted `warmup_aware_start_dates(tickers, period_years)` and
  `summarize_rolling_results(df_res, strategies, metric_label="TWR")` out of `generate_readme_tables.py`
  into `strat_backtest.py` so both the existing table generator and the new sweep script below share one
  implementation instead of duplicating the warmup-date and summary-statistics logic.

### New Script: `backtest/generate_signal_comparison.py`
- Added a script that runs a 44-variant rolling-26-year sweep at 3x leverage on `^NDX`: 20 SMA
  combinations (ATR in {1.5, 2.0, 2.5, 3.0, 3.5} x signal in {own ^NDX, S&P 500} x T+2 in {off, on}) and
  24 EMA combinations (the same grid plus a no-ATR baseline). Mechanically picks a "best real-world
  practice" combination as the highest Avg TWR among the 33 variants remaining after excluding the 11
  deepest-drawdown variants (worst quartile) out of all 44 — a rule, not a subjective call. Writes both
  sweep tables and the pick to `backtest/signal_comparison_output.md` (gitignored) for hand-copying into
  the README, following the same generate-then-transcribe pattern as `generate_readme_tables.py`.

### Docs: Published README Table 4 (`README.md`)
- Added "Table 4: 3x TQQQ — Signal & Parameter Comparison (SMA vs EMA)", fixing leverage at 3x and
  sweeping the parameters Tables 1-3 never varied. The mechanical Best Practice pick: **SMA 200, ATR x3.0,
  Signal = Own (^NDX), T+2 = Off** — 24.53% Avg TWR, -83.08% Worst DD, 12 Avg Trades. `bot.py`'s actual
  live configuration is `SMATrendFollowing(sma_window=200, t2_confirmation=True)` (default
  `atr_multiplier=2.5`) with `RECOMMENDED ACTION` driven entirely by the S&P 500 signal
  (`stats_sp500`, `bot.py:78`) — i.e. the **`x2.5 | S&P 500 (^GSPC) | On`** row, 21.77% Avg TWR,
  -83.40% Worst DD. The Best Practice pick beats that real baseline by +2.76pp Avg TWR with an
  essentially flat Worst DD (-0.32pp shallower). An earlier draft of this entry compared against the
  `x2.5 | Own (^NDX) | On` row (23.33%) instead — that was the wrong baseline, since it silently assumes
  a signal-source switch `bot.py` doesn't currently make. Adopting the Best Practice pick would require
  switching `bot.py`'s primary signal source from S&P 500 to NASDAQ-100/own-signal, not just retuning
  `atr_multiplier`/`t2_confirmation`.
- Key findings from the sweep, cited with specific row numbers in the table's commentary: an ATR dead-zone
  never helps EMA at 3x (every ATR-bearing EMA row has a deeper drawdown than every ATR-free row, and none
  beats the ATR-free rows' best Avg TWR); the S&P 500 signal isn't a robust win for either family holding
  ^NDX as the traded asset (SMA splits 4-6 in favor of the own-signal, EMA favors the own signal 11 of 12
  matched pairs); and T+2 confirmation is a net negative for SMA at 3x (helps only 2 of 10 matched pairs,
  both at the tightest ATR band) and roughly a coin flip for EMA (5 of 12 pairs).

---

## [2026-07-28] — Docs: Backtest Results Refresh & Rolling-Window Fix

### Bug Fix: Rolling Windows Shorter Than the Requested Period (`strat_backtest.py`)
- **Root cause:** `Backtester.run()` only rejected a rolling window if the sliced dataframe was completely empty. A window whose nominal start date predated a ticker's actual data history (e.g. requesting a 26-year window starting 1980 when `^NDX`/`^GSPC` data only goes back to 1985) silently truncated instead of being rejected, mixing 20-26 year windows into statistics that assumed a uniform 26-year period.
- **Fix:** Added a check in `Backtester.run()` rejecting any window whose actual data span is less than 98% of the requested `period_years`.

### New Script: `backtest/generate_readme_tables.py`
- Added a script that regenerates the three rolling-backtest tables in `README.md` from the current strategy configuration. Run manually after any change to strategy logic that should be reflected in the published results; writes to `backtest/readme_tables_output.md` (gitignored) for hand-copying into the README.

### Bug Fix: Start-Date Generation & Worst-DD Metric in `generate_readme_tables.py` (post-review)
A final whole-branch review of the refresh above caught two correctness bugs in the new script before the tables it produced were trustworthy:
- **Root cause 1 (window dates):** `monthly_start_dates()` hardcoded `start="1980-01-15"` for all three tables and relied solely on `Backtester.run()`'s 98%-tolerance check to filter bad windows. Because that tolerance is *relative* (2% of 26 years ≈ 190 days of slack), it still let windows start up to ~190 days before a ticker's real data existed, contradicting the README's own claim that windows start "from the earliest available data." **Fix:** restored the warmup-aware formula already proven in the notebook (`max(ticker start dates) + 210 calendar days`, matching the 200-day SMA/EMA indicator warmup), driven per-table by the ticker(s) that table actually needs (both base and signal ticker for Table 3's cross-signal case).
- **Root cause 2 (Worst DD):** `summarize()` computed "Worst DD" as the drawdown *of the worst-TWR window* (`df_res.loc[df_res[ret_col].idxmin(), dd_col]`) rather than the deepest drawdown observed across all windows — silently understating each strategy's true worst drawdown and disagreeing with the engine's own convention in `run_experiment_suite`. **Fix:** compute Worst DD as its own independent minimum (`df_res[dd_col].min()`).
- Also added: acceptance-rate logging per leverage tier (candidate vs. accepted window counts), a guard against a `None`-crash if every tier returns empty, and made the script's `sys.path`/output-path handling independent of the current working directory.
- Tables 1-3 were regenerated again after these fixes. Window sets landed back at the historically-expected ranges (Table 1/3: 1986-04-29 to 2000-07-28, 172 windows; Table 2: 1985-07-31 to 2000-07-28, 181 windows) with 100% window acceptance at every tier — confirming the prior 1980-start numbers had been admitting invalid windows.

### Docs: Regenerated README Backtest Tables (`README.md`)
- Tables 1-3 and their commentary were regenerated using `SMATrendFollowing(sma_window=200, atr_multiplier=2.5, t2_confirmation=True)` — the same configuration `bot.py` runs live — replacing stale numbers from before T+2 confirmation existed, then regenerated again after the window-date and Worst-DD fixes above. Added a note on T+2 confirmation to the "Strategy Logic" section and a third "Triple-Filter" bullet in "Strategy Research & Theoretical Basis" so the documented rules match both the live bot and the backtest.
- Notable findings from the refresh: with T+2 confirmation, EMA 50/200 now outperforms SMA 200 (ATR x2.5) on the S&P 500 signal (Table 2) — a reversal from the pre-T+2 numbers, where SMA led — and the same EMA lead on average/median/worst-case TWR now also shows up in Table 3 (NDX returns on a GSPC signal) at every leverage tier. On the NASDAQ-100 signal (Table 1), SMA 200 isn't an outright winner — EMA actually posts the higher average TWR at every tier — but SMA's consistently shallower drawdown at every tier is what keeps it the preferred, better risk-adjusted choice there.
- Softened Table 2's causal claim about the T+2 delay costing SMA more than it saves in avoided whipsaws — it's a plausible read, but the before/after comparison isn't a controlled same-window ablation (the window set itself also changed), so the README now says so explicitly.

### Docs: Notebook Sync Completed (`backtest/TQQQ_Trend_Strategy_Simulator.ipynb`)
- The initial refresh updated 4 of 5 `SMATrendFollowing()` constructions in the notebook to pass `t2_confirmation=True`; the review caught the 5th (in the "Advanced: Configurable Metric & Tax Comparison" cell), which was fixed along with the hardcoded result-column names in that same cell (the strategy's display name changes to include `[T+2]` once the flag is set).

### Cleanup
- Removed 5 stale/broken or accidental files that were no longer part of any workflow: `run_rolling_comparison.py`, `test_defensive_options.py`, `test_short_strategy.py`, `analyze_covid.py` (stale scripts), and `bot_history.txt` (an accidental UTF-16 `git log -p` text dump, not a script).

---

## [2026-07-23] — Feature: Dynamic Defensive Rotation Reporting

### New Feature: Dynamic Rotation (`bot.py`, `strat_backtest.py`)
- **Momentum-Based Selection**: Added a live absolute momentum calculator (`get_current_defensive_rotation`) to evaluate KMLM (Managed Futures), TLT (Long-Term Bonds), GLD (Gold), and SHY (Short-Term Treasuries). It calculates a rolling 126-day (6-month) momentum for each asset.
- **Discord Bot Update**: Upgraded the bot's "ASSET ALLOCATION" section. The bot now explicitly tells you which defensive asset has the highest momentum (the "winner") and should be held during a sell signal. It displays the live percentages for all four assets, and also explicitly labels `SHY` as `SHY / SGOV` to remind users that ultra-short T-Bills serve the exact same purpose as cash.

---

## [2026-07-22] — Feature: T+2 Confirmation Delay & Strategy Optimization Analysis

### New Feature: T+2 Signal Confirmation (`strat_backtest.py`, `bot.py`)
- **T+2 Mechanism**: Added `t2_confirmation` parameter to `SMATrendFollowing`. When enabled, buy/sell signals must persist for two consecutive trading days (`rolling(window=2).min() == 1`) before executing a state change. This prevents "whipsaw" false signals from triggering trades on a single day of high volatility.
- **Bot Output**: Updated `bot.py` to display the exact upper and lower ATR bounds so that it is clear when price approaches a threshold. Also added a `Pending SELL/BUY` warning that displays on the first day of a trend change while waiting for the T+2 confirmation.
- **Ablation Study**: Conducted a 20-year ablation study on ATR bounds (14 vs 50) and defensive asset holds (Cash vs KMLM+SGOV). Concluded that T+2 confirmation alone offers the best risk-adjusted performance boost while a 50-day ATR and managed futures blend underperformed the baseline.

---

## [2026-07-26] — Bot Reporting Enhancements

### Feat: ATR Channel Bounds in Discord Report (`bot.py` & `strat_backtest.py`)
- **Enhancement:** The daily Discord report now explicitly displays the numerical upper and lower bounds of the ATR channel.
- Updated `bot.py`'s `format_signal_section` template to format and include `ATR Channel: <lower> - <upper>`.

---

## [2026-07-22] — Bug Fix: yfinance SQLite Database Locking

### Bug Fix: `OperationalError` on yfinance Rate-Limit (`strat_backtest.py`)
- **Root cause:** yfinance downloads multiple tickers simultaneously using threads by default. It relies on an internal SQLite cache (via `requests_cache`), which can occasionally throw `OperationalError('database is locked')` when concurrent threads try to access it simultaneously on GitHub runners.
- **Fix:** Added `threads=False` to the `yf.download` call in `_download_with_retry` to prevent concurrent database writes.
- **Fix:** Wrapped the `yf.download` call in a `try...except Exception` block to catch `OperationalError` and other unexpected exceptions. This ensures the script doesn't crash on transient errors but instead moves gracefully into the exponential back-off retry loop.

---

## [2026-07-14] — Rate-Limit Resilience & Download Refactor

### Bug Fix: `IndexError` on yfinance Rate-Limit (`strat_backtest.py`)
- **Root cause:** Yahoo Finance rate-limits GitHub Actions runners (shared IPs used by many projects).
  When rate-limited, `yf.download` silently returns an empty DataFrame. The subsequent `.iloc[-1]`
  call on an empty Series raised `IndexError: single positional indexer is out-of-bounds`, masking
  the true cause.
- **Fix:** Added a module-level `_download_with_retry(tickers, period, max_retries=5)` helper that
  retries the download up to 5 times with exponential back-off (15 s → 30 s → 60 s → 120 s).
- **Fix:** Added a per-ticker empty-DataFrame guard after slicing the MultiIndex result. Raises a
  descriptive `RuntimeError` naming the missing tickers instead of the cryptic `IndexError`.

### Refactor: Single Shared Download (`bot.py` + `strat_backtest.py`)
- `generate_market_report` previously triggered **two** separate `yf.download` calls (one for the
  NDX signal, one for the S&P 500 signal), doubling rate-limit exposure on every run.
- Refactored to perform **one combined download** — `"QQQ TQQQ SPY ^VIX"` — at the top of
  `generate_market_report` and pass the resulting DataFrame to both `get_live_stats` calls via a
  new optional `data=` parameter.
- `BaseStrategy.get_live_stats` and `SMATrendFollowing.get_live_stats` both accept `data=None`;
  when `data` is supplied the download step is skipped entirely. Standalone callers that omit
  `data` continue to work unchanged.
- `_download_with_retry` exported from `strat_backtest` and imported in `bot.py`.

### Code Quality
- Renamed local variable `tqqq` → `leveraged_df` in `BaseStrategy.get_live_stats` — the leveraged
  ticker is not always TQQQ (e.g. the S&P 500 call passes `"SPY"`).
- Renamed returned dict key `"tqqq_price"` → `"leveraged_price"` for the same reason; updated
  the corresponding reference in `bot.py`.

---

## [2026-07-12] — Cross-Signal Backtesting

### New Feature: `signal_ticker` Parameter
- Added `signal_ticker` parameter to `Backtester`, `RollingBacktester`, and `run_experiment_suite`.
- When `signal_ticker` differs from `base_ticker`, the strategy generates `in_market` signals from the
  signal ticker's price/indicator data, but portfolio returns are computed from the base ticker's daily moves.
- Enables experiments such as *"trade TQQQ (3x NDX exposure) using S&P 500 trend signals"*:
  ```python
  Backtester(base_ticker="^NDX", signal_ticker="^GSPC", leverage=3)
  RollingBacktester(base_ticker="^NDX", signal_ticker="^GSPC", ...)
  run_experiment_suite(..., base_ticker="^NDX", signal_ticker="^GSPC")
  ```
- Both caches are pre-warmed before parallel threads launch in `RollingBacktester.run()`.
- Dates with no data in the return ticker are dropped automatically (handles different listing histories).

### Experiment Results: NDX 3x — Own Signal vs GSPC Signal (SMA 200, ATR x2.5)
*171 rolling 26-year windows, 1986-04-29 to 2000-06-28*

| Leverage | Setup | Avg TWR | Worst TWR | Worst DD | Avg Trades |
| :--- | :--- | ---: | ---: | ---: | ---: |
| 3x | NDX own signal | 23.57% | 10.53% | -81.38% | 14.9 |
| 3x | **NDX + GSPC signal** | **23.59%** | **12.04%** | -83.79% | **11.7** |
| 2x | NDX own signal | 20.71% | 10.96% | -62.51% | 14.9 |
| 2x | NDX + GSPC signal | 20.37% | 11.62% | -64.66% | 11.7 |
| 1x | NDX own signal | 13.95% | 8.48% | -35.77% | 14.9 |
| 1x | NDX + GSPC signal | 13.64% | 8.64% | -35.77% | 11.7 |

Key finding: GSPC signal on NDX produces nearly identical returns at 3x (+0.02% avg TWR) with ~3 fewer
trades per period and a higher worst-case floor (12.04% vs 10.53%). Slightly worse worst drawdown
(-83.79% vs -81.38%) because GSPC exits later when NDX crashes faster than the broader market.

---

## [2026-07-11] — Engine Overhaul & Code Quality

### Execution Model
- **Next-day open execution:** Orders now execute at the *following day's open*, not the signal day's close.
  Entry days earn the open→close return at leverage; exit days capture only the overnight gap at leverage.
  This eliminates look-ahead bias that existed in the original same-day execution model.

### Performance & Architecture
- **Vectorised portfolio math:** `_run_portfolio_math` now pre-computes the full daily-return array as a
  single NumPy vectorised pass before the scalar accounting loop. Eliminates `itertuples` and per-row
  Python branching — significant speedup for long histories.
- **Parallel rolling backtests:** `RollingBacktester` uses `ThreadPoolExecutor` (up to 8 workers).
  The signal cache is pre-warmed before threads launch so all workers read-only — no concurrent downloads.
- **Concurrent live data fetch:** `get_live_stats` downloads all 3 tickers (monitor, leveraged, VIX)
  simultaneously via a thread pool, ~3x faster than sequential `yf.download` calls.

### Tax Simulation
- Added `apply_tax` parameter to `Backtester` and `run_experiment_suite`.
- When enabled, US capital gains tax is deducted on each realised gain at exit:
  - **Long-term (>365 days held):** 15%
  - **Short-term (<=365 days held):** 25%
- Tax drag is reflected in both the final portfolio value and the after-tax TWR.
- Per-trade log entries include `tax_paid` and `tax_type` fields.
- Global rate constants `TAX_LONG_TERM_RATE` and `TAX_SHORT_TERM_RATE` at the top of `strat_backtest.py`.

### TWR Accuracy
- TWR is now annualised using **actual trading days** (`twr_index ** (252 / len(df))`) rather than the
  configured `period_years`. More accurate for partial periods and data gaps, especially in rolling backtests.

### Configurable Metric Key
- `RollingBacktester.__init__` now accepts `metric_key` (default `"strategy_twr"`) and `metric_label`
  (default `"TWR"`), allowing rolling comparisons to rank by any result field such as `"final_value"` or
  `"max_drawdown"`.

### Cache Management
- Added `cache_clear()` top-level function that flushes both `DATA_CACHE` and `SIGNAL_CACHE`.
  Call when changing indicator parameters not covered by the cache key (e.g. ATR period, borrow rate table),
  or to force a fresh `yfinance` download after market close.

### Live Signal — Position Duration
- `get_live_stats` now returns `days_in_current_state` and `state_since` fields.
- Discord/console report shows how many consecutive trading days the strategy has been in the current
  state (invested or cash) and the calendar date that streak started.

### Bug Fixes
- Fixed `f.result()` called twice inside `RollingBacktester.run()` list comprehension — results are now
  collected in one pass (`raw = [f.result() for f in futures]`) then filtered.
- Fixed `SMATrendFollowing._add_indicator_logic` silently using wrong SMA when `sma_window != 200` —
  SMA is now always recomputed from `self.sma_window`.
- Fixed `_calculate_trade_stats` counting trades from the full data history instead of the sliced test
  period, causing inflated trade counts.
- Replaced `raw_signal.shift(1) == True` with `np.where(shifted.isna(), False, shifted).astype(bool)`
  in `VolatilityFilter`, `EMACrossover`, and `RSIMeanReversion` — correct NaN handling and eliminates
  a pandas `FutureWarning` about object-dtype downcasting.
- Fixed stale step numbering comment in `Backtester.run()` (was 1→2→2→3→4, now 1→2→3→4→5).
- `signal_changed.txt` in `bot.py` is now only written when the signal actually flips, so the file's
  mtime is a reliable change indicator.

### Dead Code Removed
- Removed `calculate_signal()` from `bot.py` (35-line duplicate of strategy logic, never called).
- Removed orphan `_get_data()` from `Backtester` (replaced by `get_cached_data()`).
- Removed broken `get_report_fields()` override from `RSIMeanReversion`.
- Removed dead `if "cash_log" in final_results: del ...` guard from `Backtester.run()`.
- Removed unused `total_trades` accumulation inside `generate_signals()` (double-counted old trades).

### Import Cleanup (`bot.py`)
- Replaced `from backtest.strat_backtest import *` with explicit `from backtest.strat_backtest import SMATrendFollowing`.
- Removed unused `import yfinance as yf` and `import datetime`.

---

## [2026-07-10] — Initial Release

- `Backtester` engine with SMA 200 + ATR buffer strategy.
- `RollingBacktester` for multi-period analysis.
- Discord webhook integration via `bot.py`.
- GitHub Actions workflow for daily automated reporting.
