# TQQQ-Trend-Follower-Bot

### **Project Overview**
This project is an automated trading monitor system designed for long-term investors tracking 3x leveraged ETFs like TQQQ. It layers a **200-Day SMA + ATR trend signal**, **dual-signal agreement** (the NASDAQ-100 and S&P 500 must concur), a **trailing stop** for crash protection, and an **A2 staged exit** (sell 2/3 on exit, hold 1/3 up to 20 trading days) into a single daily recommendation — aiming to compound through bull markets while exiting defensively before systemic drawdowns. See [How It Works](#how-it-works) for the mechanics.

> **Interactive report & charts (中文圖文版):** [jerry0815.github.io/trade-bot/](https://jerry0815.github.io/trade-bot/) — auto-synced from this repository.

---

## TL;DR

**The strategy:** hold **3× TQQQ only when the NASDAQ-100 *and* S&P 500 both trend bullish** (200-day SMA + 2.5·ATR); on an exit, apply **A2 staged exit** (sell 2/3 at next open, hold 1/3 for up to 20 trading days — buy back to full if the signal re-enters, else sell the remaining 1/3 on day 20) and rotate sold capital to defensive assets / cash. A **tax-advantaged** account runs **D + A2** (adds an **8% / 60-day S&P trailing stop** for crash protection); a **taxable** account runs **C + A2** (skips the stop because its extra turnover is net-negative after tax). One daily recommendation, from `bot.py`.

**Performance** — 26-year rolling windows (pre-A2 baseline), next-day-open execution, era-accurate borrow rates + tax modeling ([methodology](docs/strategies/methodology.md)):

| Configuration | Avg annual return | Worst drawdown | Trades / 26y |
| :--- | ---: | ---: | ---: |
| Dual-signal **+ trailing stop** (tax-advantaged) | **24.6%** | **−65%** | ~18 |
| Dual-signal, no stop (taxable) | 25.8% | −85% | ~9 |
| Buy & Hold 3× (baseline) | 3.1% | −100% | 1 |

On a single continuous 1990–2026 path in the production `strat_backtest.py` engine, the pre-A2 D config returns **≈21.6%/yr** at **≈−65% max drawdown**, with **Sharpe ≈ 0.64** and **Calmar ≈ 0.33** (adding A2 lifts this to **23.8%/yr**, **−63% max drawdown**, **Sharpe 0.67** — see [staged-exit-analysis](docs/staged-exit-analysis-2026-12.md); an earlier `options/reconstruct_tqqq.py` proxy with calibrated alpha and flat 4.5% cash yield gave ~29% / −61% / Sharpe 0.67 / Calmar 0.47).

**In one line:** it turns a 3× ETF that Buy & Hold takes to ~−100% through the dot-com and 2008 bears into a survivable ~25%/yr compounder — at the cost of a still-deep ~−65% worst case, which is leverage's structural floor (dropping to 2× roughly halves it). Options overlays, an EMA signal, and volatility-targeted sizing were all tried and **did not improve on this** — see [Explored and set aside](#explored-and-set-aside-negative-results).

---

### How It Works

`bot.py` produces one daily recommendation by stacking four layers, each fixing a weakness of the layer before it. The Discord report shows the underlying signals for transparency, but the headline **recommended action** is the combined verdict of all four. Each layer has its own strategy doc with the full mechanics, backtests, and caveats:

*   **Layer 1 — Core trend signal ([SMA 200 + ATR buffer](docs/strategies/core-trend-signal.md)).** Classifies each index's trend against a 200-day SMA with a volatility buffer sized by Average True Range — bullish above `SMA200 + 2.5*ATR`, bearish below `SMA200 - 2.5*ATR`, hold in between. The ATR buffer widens in volatile markets and tightens in calm ones so the strategy doesn't react to every minor wiggle.
*   **Layer 2 — Noise filter ([dual-signal agreement](docs/strategies/dual-signal-agreement.md)).** Flips state only when **both** the NASDAQ-100 (^NDX) *and* the S&P 500 (^GSPC) independently agree; if they disagree, it holds the prior position. This filters single-signal head-fakes. It still trades ^NDX (TQQQ) exposure — the S&P is a second confirming vote, not a separate position.
*   **Layer 3 — Crash protection ([trailing stop](docs/strategies/trailing-stop.md)).** A faster safety net for sharp crashes the slow trend signal would miss: while in a position, track the running peak of the *unleveraged* S&P 500 since entry; the day it closes **8% below that peak**, exit immediately, then block re-entry for a **60-trading-day cooldown**.
*   **Layer 4 — Staged exit ([A2](docs/staged-exit-analysis-2026-12.md)).** Exits usually fire after a sharp drop that is often followed by a short-term bounce. Instead of liquidating 100% in one open, A2 sells **2/3** at the next open and keeps **1/3** for up to **20 trading days** — buying back to 100% if the signal re-enters inside the window, or selling the last 1/3 on day 20.

```mermaid
flowchart LR
    Cash([In cash]) -->|both bullish| Pos([In position 100%])
    Pos -->|S&P falls 8% or trend bearish| A2([A2 window: hold 1/3, 20d])
    A2 -->|re-entry inside 20d| Pos
    A2 -->|day 20 reached| Cash
```

The **recommended action** is printed twice — once for a **tax-advantaged account (D + A2)** (with the trailing stop) and once for a **taxable account (C + A2)** (dual-signal + A2, *without* the stop), because the stop's extra turnover is a net-negative return trade after tax (see [Tax Treatment](docs/strategies/tax-treatment.md)).

When the recommendation is **out of TQQQ** (~30% of the time), the report also suggests a **[defensive rotation](docs/strategies/defensive-rotation.md)** — hold the strongest of KMLM / TLT / GLD / SHY by 126-day momentum instead of cash. A proxy-extended backtest (assets spliced onto validated longer-history proxies) shows it adds a **modest ~+3 to +6pp CAGR vs actually holding SGOV** during out-of-market periods, but the drawdown benefit is *not* robust (the −49%→−41% cut was a 2022-specific effect that 2008 didn't repeat) and the managed-futures leg rests on a weak proxy. So it's a small return sweetener, kept as a **live suggestion** rather than a production default — the headline numbers above (cash-modeled) slightly *understate* returns, but the strategy stands on the trend rule + trailing stop + A2.

### Explored and set aside (negative results)

Several ideas for improving the strategy were tested and **none beat the production
trend rule** — recorded here (and elaborated in the
[research retrospective](docs/research-retrospective-2026-08.md)) so they aren't
re-explored:

- **Options overlay** — a self-contained [`options/`](options/) package tested a
  covered call, a two-sided premium engine, a protective-put hedge, a collar, and a
  put-only structure on the 3× TQQQ sleeve. None beat the bare trend rule at any
  strike, on the single-signal *or* production allocation (Calmar: bare Trend
  0.35–0.47 vs every overlay ≤ 0.18; the collar is net-negative). Earlier "collar
  wins" drafts were a pricing artifact from two backtesting bugs (a 1-day sleeve
  lookahead and a strike-selection-vs-pricing vol mismatch), now fixed. Dropped as an
  execution candidate; kept as a documented negative finding. See
  [Options Overlay](docs/strategies/options-overlay.md).
- **EMA 50/200 signal** (vs SMA 200 in the dual-signal rule) — ~neutral in practice.
- **Volatility-targeted position sizing** — ~neutral (Sharpe unchanged across both
  the 1990–2026 and 2010+ eras); it is redundant with a trend rule that already
  rotates to cash in high-volatility (bear) regimes.
- **High-frequency EMA(5/15/30) + QQQ 20d vol rotation (V2.0) & alternative de-leveraging indicators** — in tax-exempt, strict T+1 open execution (`Vol < 30%`, ≤10 bps slippage), V2.0 beats `D+A2 3×` on 40-year drawdown/UPI (−52% MDD, 3.4y max underwater; 50/50 blend with `D+A2` reaches 23.9% CAGR / −51.9% MDD), but ~14 switches/yr (up to 8/mo) and steep +1d execution-delay decay (solo CAGR 22.0% → 18.8%) make it unsuitable as a low-frequency manual default. Separately, 8 families (30+ rules) of non-8% de-leveraging indicators on `C` (SMA50/100, VIX, vol-ratio, BAA10Y credit spread, momentum/RSI, cross-asset ratios, dynamic DD/vol gearing) all underperform static **`C+A2 2.5× / 2.0×`** over 40 years. See [V2.0 & C+A2 2.5× research](docs/v2-ema-vol-and-c-a2-research-2026-12.md).

**Takeaway:** the trend strategy is near its practical optimum. The only lever that
meaningfully changes its deep (−50% to −65%) worst-case drawdowns is **leverage**
(2× roughly halves the worst case for a modest return give-up), not a smarter signal.

---

### Backtesting Methodology

All results are produced by rolling 26-year backtests stepped forward **monthly** from the earliest available data through 2000-07, exposing every strategy to the Dot-com crash, 2008 GFC, COVID crash, and 2022 rate-shock bear. The engine uses next-day-open execution, era-accurate historical borrow rates, and a money-market cash yield, and reports two drawdown metrics (peak-to-trough and vs-initial-capital). Full engine details and metric definitions: **[Methodology](docs/strategies/methodology.md)**.

Backtest parameters: **26-year** rolling windows · **$10,000** lump sum (no DCA) · pre-tax (except the [Tax Treatment](docs/strategies/tax-treatment.md) doc).

---

## Backtest Results — Final Decision

The bot's recommended configuration is **3x TQQQ, SMA 200 (ATR ×2.5) + dual-signal agreement**, differing only by account type. Headline rolling-backtest performance vs the Buy & Hold baseline:

| Configuration | Account | Avg TWR | Worst DD | Avg Trades |
| :--- | :--- | ---: | ---: | ---: |
| Dual-signal agreement (no stop) | Taxable | **25.81%** | -84.95% | 9 |
| Dual-signal agreement + Trailing Stop 8%/60d | Tax-advantaged | 24.59% | **-64.78%** | 18 |
| Buy & Hold (baseline) | — | 3.10% | -99.98% | 1 |

*26-year rolling backtest, 172 windows, 3x ^NDX (TQQQ). The trailing stop trades ~1pp of average return for a ~20pp shallower worst-case drawdown; in a taxable account the stop is a net-negative return trade after tax, so it is dropped there.*

#### Shorter-horizon view — 10-year rolling windows (with Sharpe + 1× baseline)

The same configs run over **10-year** windows instead of 26, which yields a much larger, more granular return distribution (365 windows) and lets the worst-case be read per-decade rather than per-generation:

| Cfg | Strategy | Avg CAGR | Med CAGR | Worst-window CAGR | % windows <0 | Avg Sharpe | Mean maxDD | Worst DD |
| :-- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A | SMA + T+2 (live baseline) | 23.6% | 23.6% | −4.5% | 0.8% | 0.66 | −69.2% | −83.4% |
| B | A + GSPC stop 8%/60d | 25.3% | 25.4% | −2.4% | 0.8% | 0.70 | −55.4% | −64.8% |
| C | Dual-signal (no T+2) | 28.4% | 29.6% | −6.7% | 1.4% | 0.71 | −69.2% | −84.9% |
| **D** | **Dual-signal + GSPC stop 8%/60d** (recommended) | **26.5%** | 26.4% | **−2.8%** | **0.8%** | **0.72** | −55.4% | **−64.8%** |
| BH | Buy & Hold ^NDX **1× (index)** | 13.6% | 13.9% | −8.4% | 7.7% | 0.67 | −53.9% | −82.9% |

*365 monthly-overlapping 10-year windows (starts 1986–2016), next-day-open execution, pre-tax, cash when out of market. A–D are 3× ^NDX (TQQQ exposure); BH is the unleveraged NASDAQ-100 index at 0% fee. Sharpe is annualized on daily returns at rf = 0 (252-day convention). Because the windows overlap monthly, adjacent decades share ~99% of their data — they are not independent samples, so this distribution understates true sampling variance.*

**Reading the table:**

- **% windows <0** — the share of the 365 rolling decades whose *annualized return came out negative* (i.e. a losing 10-year hold). It measures how *often* a bad decade happened, not how deep it was (that's the drawdown columns). Only ~0.8% of decades lose money for D, vs 7.7% for simply holding the index.
- **GSPC stop 8%/60d** — the crash-protection trailing stop (`^GSPC` = the S&P 500 index). While in a position, track the running peak of the **unleveraged** S&P 500 since entry; the day it closes **8% below that peak**, exit immediately, then block re-entry for a **60-trading-day cooldown**. Configs B and D add this stop; A and C do not — which is why B/D share the shallower drawdown floor (−65% worst vs −85%), since the stop, not the entry rule, sets the drawdown.
- **Two takeaways:** (1) 3× leverage nearly doubles the index's CAGR (D 26.5% vs BH 13.6%) but is almost Sharpe-neutral (0.72 vs 0.67) — the payoff is more absolute return for a survivable drawdown, not a better risk-adjusted ratio. (2) D's worst-case drawdown (−65%) is actually *shallower* than buying and holding the raw index (−83%), because the trend rule + stop exit the dot-com and 2008 bears that a 1× hold rides all the way down.

#### Multi-Dimensional Risk Profile (Beyond MaxDD)

Single-point MaxDD and Calmar can mask recurring drawdowns, whipsaw drag, and recovery duration. Evaluating the live `D+A2` / `C+A2` configurations on the project's **revised 4-dimension risk dashboard** (1986–2026 continuous path, `python backtest/risk_dashboard.py`; full breakdown + Kelly/CRRA frontier + stop-alternatives screen + stationary bootstrap in [risk-dashboard-analysis](docs/risk-dashboard-analysis-2026-12.md)):

| Configuration | CAGR | MaxDD | Ulcer Index | UPI (ex Rf) | CER ($\gamma=2 / 3$) | Max Underwater | Time ≤ −30% / −50% | 5y MDD Med | 5y Loss% / P5 | 21d CVaR 5% (Worst) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **D+A2 3×** (tax-advantaged) | **22.5%** | −64.5% | 31.9% | 0.61 | **17.8%** / 12.1% | 6.0y | 41.3% / 10.4% | −50.5% | 7.0% / −3.8% | −27.1% (−49.1%) |
| **C+A2 3×** (taxable, after-tax) | 20.8% | −86.2% | 54.0% | 0.33 | 13.9% / 5.5% | 13.9y | 65.5% / 52.8% | −61.3% | 11.2% / −7.8% | −31.7% (−69.1%) |
| **D+A2 2.5×** (50% TQQQ + 50% QLD) | 21.1% | −55.1% | 26.2% | 0.69 | **17.8%** / 13.5% | 4.2y | 30.7% / 3.9% | −43.9% | 5.8% / −1.1% | −22.8% (−42.5%) |
| **D+A2 2×** (QLD tier) | 18.9% | **−46.2%** | **20.8%** | **0.76** | 16.8% / **13.8%** | **3.5y** | **15.3% / 0.0%** | **−36.6%** | **4.4% / +1.1%** | **−18.5%** (−35.4%) |
| *Benchmark* BH 1× (^NDX) | 13.3% | −83.0% | 36.7% | 0.28 | 9.9% / 5.8% | 16.5y | 33.3% / 26.8% | −32.9% | 12.4% / −7.5% | −15.4% (−37.4%) |

- **−50% is normal for `D+A2 3×`, not a 2000-only outlier:** its 5-year rolling MDD median is **−50.5%** even in 2010–2026, with 41.3% of trading days at ≥30% below peak and 8/40 whipsaw years (negative while `^NDX 1×` rose — including 2025–2026).
- **`C+A2 3×` avoids V-turn stop-outs** (2020–2026 CAGR 23.8% vs D+A2 8.7%) **at the cost of severe left-tail duration** (after-tax −86.2% MaxDD, 13.9y max underwater, 75% of bootstrap 26y paths dipping below −80%).
- **No single-rule stop beats D's 8%/60d:** 15 alternative stop mechanisms (early unlock on peak/SMA50/EMA20, Chandelier ATR, cooldown gear-down — see [`stop_alternatives_screen.py`](backtest/stop_alternatives_screen.py)) all break down in the 2000 dead-cat bounce (−85% to −90% MaxDD) or fail plateau checks. Running **D+A2** (tax-advantaged) alongside **C+A2** (taxable) already provides zero-parameter stop diversification (`50/50` 3× pre-tax lifts CAGR to **23.7%** and 2020–2026 to **17.2%**).
- **Leverage & utility sizing:** **3×** maximizes long-horizon wealth (≥10y, beating 2× in 94% of 10-year windows), while **2.5×** maximizes aggressive risk-adjusted utility (same $\text{CER}(\gamma=2) = 17.8\%$ as 3×, giving up only 0.9pp/yr at 5% borrow rates and 0.5pp/yr after tax on `C+A2`) and **2× (QLD)** eliminates −50% drawdowns entirely (0.0% of days, highest Martin Ratio 0.76).

---

## Low-Risk Variant — keep the signal, drop the leverage

For capital that can't take D's −65% drawdown, such as a portfolio after reaching a FIRE goal, hold an **unleveraged** fund on a trend signal and move out of market to **momentum-gated intermediate Treasuries**. Treasuries are held only while their 126-day momentum is positive; otherwise the sleeve sits in cash. Two picks, one per family:

| Family | Rule | 1992–2026 CAGR | Sharpe | Max DD | 2008+ (out-of-sample) CAGR / Sharpe / Max DD |
| :--- | :--- | ---: | ---: | ---: | :--- |
| **US-focused** | Production **D signal → S&P 500 1×**; out → gated Treasuries | **9.4%** | **0.88** | **−14%** | 8.1% / 0.77 / −14% |
| **Global** | **VT's own** SMA200 ±2.5·ATR band (no stop); out → gated Treasuries | 8.8% | 0.82 | −17% | 6.8% / 0.62 / −17% |
| Blend | 50% US (D signal → S&P, out → cash) + 50% Global | 8.6% | **0.92** | −14% | 7.1% / 0.71 / −14% |
| *Benchmark* | VT buy & hold | 7.8% | 0.51 | −57% | 6.9% / 0.43 / −54% |
| *Benchmark* | 60/40 VT / total bond | 6.2% | 0.62 | −38% | 5.0% / 0.47 / −37% |
| *Benchmark* | S&P 500 buy & hold | 10.1% | 0.62 | −56% | 10.4% / 0.60 / −52% |

*How these were computed:* close-to-close daily returns with the signal lagged one day. Assumes a non-US investor with 30% withholding on US dividends and interest; pre-capital-gains tax. VT before 2008 is the MSCI World + EM splice, so 2008+ is the honest test. Reproduce with `python backtest/low_risk_screen.py`.

**Takeaways**

- **Returns stay close to buy and hold; the worst drawdown drops to about a third.** The trend versions avoid most of 2000–02 and 2008. Gated Treasuries kept 2022 at about −3% to −5%.
- **What each family needs:**
  - **US:** keep D's 8% S&P stop. Without it, 2022 runs to −17%.
  - **Global:** use VT's *own* band with **no stop**. Trailing stops (6–8%) and dual rules on 1× VT fail out-of-sample (2008+ Sharpe 0.12–0.48): ordinary corrections trigger them, then the 60-day cooldown keeps you out.
- **Costs:** the strategies are out of the market about 30% of the time and re-enter late after V-shaped rebounds, so they trail strong bull markets. Since 2008 the US pick returned 8.1% a year versus 10.4% for S&P buy & hold. Plan for a real-world drawdown of about −25% to −30%; a trend filter can't dodge a one-day crash.
- **In a FIRE simulation** (start NT$30M, NT$0.5–1M a year spending, 20 years, Taiwan AMT):
  - The global pick and the US signal (simulated with the out → cash version) **never fell below NT$20M** in real terms.
  - VT buy & hold did so in 54–81% of start dates (Round 1, 1990–2006 starts; 65–83% in `fire_plan_simulation` Round 2, 1993–2006 starts); 60/40 in 26–60% (Round 2: 26–63%).
  - Details: [FIRE handoff](docs/fire-handoff/FIRE_research_handoff.md).

Full tables, including rejected variants (VT stops, dual VT/S&P, 2×, vol targeting, GEM): [low-risk-sharpe-research](docs/low-risk-sharpe-research-2026-12.md). Research only — not wired into `bot.py`.

### Strategy docs (detail + full tables)

Each strategy/feature has its own doc with the mechanics, its full result tables, narrative, and caveats. Headline result per feature:

| Strategy / feature | Headline result | Doc |
| :--- | :--- | :--- |
| **Core trend signal** (SMA 200 + ATR) | SMA 200 (ATR ×2.5) beats Buy & Hold at every leverage tier with a shallower drawdown; ~23% Avg TWR at 3x vs 3.1% B&H. | [core-trend-signal](docs/strategies/core-trend-signal.md) |
| **Dual-signal agreement** | Best return + fewest trades of any signal rule: 25.81% Avg TWR, 9 trades — beats single-signal and T+2. | [dual-signal-agreement](docs/strategies/dual-signal-agreement.md) |
| **Trailing stop** (crash protection) | Largest drawdown reducer in every crash: e.g. dot-com -83% → -51%, COVID -70% → -43%; Worst DD -85% → -65%. | [trailing-stop](docs/strategies/trailing-stop.md) |
| **Defensive rotation** (out-of-market sleeve) | Best-momentum of KMLM/TLT/GLD/SHY beats **holding SGOV** by ~+3 to +6pp CAGR while out of TQQQ (proxy-extended to 2000/2007), but the drawdown benefit isn't robust and the managed-futures proxy is weak. A modest return sweetener; live suggestion, not a production default. | [defensive-rotation](docs/strategies/defensive-rotation.md) |
| **Velocity stop** (alternative) | Equal-or-better crash protection than the peak stop but a real 3-6× larger return cost and *more* trades — not adopted. | [velocity-stop](docs/strategies/velocity-stop.md) |
| **QQQ (1x)** | Unleveraged cross-check: dual-signal agreement again best at 14.69% Avg TWR / 9 trades; validates Table 1's 1x tier. | [qqq-1x](docs/strategies/qqq-1x.md) |
| **Staged exit (A2)** | On an exit sell 2/3, keep 1/3 for up to 20 trading days (buy back on re-entry): 10-yr avg C 26.3% → 27.2% after-tax, D 26.5% → 28.6% pre-tax, Sharpe +0.02–0.03; staged entry, B-class and day-20-neutral variants not better. | [staged-exit-analysis](docs/staged-exit-analysis-2026-12.md) |
| **Sharpe-improvement screen** | No signal tweak (VIX, ensembles, credit spread) beats D; momentum-gated Treasuries while out + 20% 2× Treasuries lifts Sharpe 0.64 → 0.70 at 22% CAGR, MaxDD −65% → −55% (screen, pre-tax). | [sharpe-improvement-research](docs/sharpe-improvement-research-2026-12.md) |
| **Low-risk / high-Sharpe** (unleveraged trend) | Keep the signal, drop the leverage. US: D signal → S&P 1×, out → momentum-gated Treasuries: 9.4% CAGR, Sharpe 0.88, MaxDD −14% (2008+: 8.1% / 0.77 / −14%). Global: VT's own SMA200 ±2.5 ATR band (no stop) → gated Treasuries: 8.8% / 0.82 / −17% vs VT B&H 7.8% / 0.51 / −57%. Stops and dual rules hurt on 1× VT. | [low-risk-sharpe-research](docs/low-risk-sharpe-research-2026-12.md) |
| **Risk dashboard & tail-risk** (4-dimension framework) | Evaluates `D+A2`, `C+A2`, and `2×` QLD on 5y rolling MDD, Ulcer Index / Martin Ratio, recovery duration & whipsaw years, rolling 21d CVaR 5%, stop fragility, and 2,000-path stationary bootstrap (`backtest/risk_dashboard.py`, `backtest/bootstrap_tail_risk.py`). | [risk-dashboard-analysis](docs/risk-dashboard-analysis-2026-12.md) |
| **V2.0 EMA/Vol rotation & `C+A2 2.5×` synthesis** | Evaluates high-frequency TQQQ EMA(5/15/30) + QQQ 20d vol rotation (50/50 blend with `D+A2` hits 23.9% CAGR / −51.9% MDD at 10 bps, but +1d execution delay erodes edge), 8 families of alternative de-leveraging indicators (all fail vs static `2×`/`2.5×`), and 20-year `C+A2` pain profile confirming **`C+A2 2.5×` (50% TQQQ + 50% QLD)** as the low-frequency sweet spot. | [v2-ema-vol-and-c-a2-research](docs/v2-ema-vol-and-c-a2-research-2026-12.md) |
| **Tax treatment** | After tax, the stop's return edge inverts for the dual pair (23.61% no-stop vs 19.82% with stop) — hence no stop in taxable accounts. | [tax-treatment](docs/strategies/tax-treatment.md) |
| **Global equities** (MSCI World+EM → VT) | Strategy ranking holds on a global base — EMA 50/200 leads at every tier — at lower return levels than US tech (reconstruction cross-check). | [global-equities](docs/strategies/global-equities.md) |
| **Options overlay** (negative result) | No overlay (covered call / collar / protective put) beats the bare trend rule once two backtest bugs are fixed (Calmar: Trend 0.35–0.47 vs all overlays ≤ 0.18; collar net-negative). Dropped; kept as a documented negative finding. | [options-overlay](docs/strategies/options-overlay.md) |

---

### **Website data**

The research numbers on [jerry0815.github.io](https://jerry0815.github.io/trade-bot/) are exported from this repo by [`scripts/export_site_data.py`](scripts/export_site_data.py):

```bash
python scripts/export_site_data.py --out <dir>   # writes tradebot.json and lowrisk.json
```

It only reads committed outputs and docs (`backtest/*_output.md`, this README, `docs/**`) with the standard library — no network, no re-run backtests. Regenerate those outputs, commit, and the site picks the new numbers up on its next build. On every push to `main`, [`.github/workflows/notify-site.yml`](.github/workflows/notify-site.yml) triggers that build right away if the `SITE_DISPATCH_TOKEN` secret is set (a fine-grained token with Contents read/write on `jerry0815/jerry0815.github.io` only); without it the site still rebuilds daily.

---

### **Changelog**

See [CHANGELOG.md](CHANGELOG.md) for a full history of changes with dates.

---

### **Strategy Research & Theoretical Basis**
The bot implements a **trend-following strategy** for leveraged ETFs, grounded in a few quantitative-finance principles (the mechanics themselves are in [How It Works](#how-it-works)):

1. **Trend-filtering for leveraged ETFs:** Leveraged ETFs suffer from *volatility decay*. Research (e.g. Meb Faber) shows that 200-day trend filters effectively "clip the left tail" of risk, preventing catastrophic drawdowns during secular bear markets.
2. **Layered noise-and-crash filtering:** the ATR buffer, dual-signal agreement, trailing stop, and A2 staged exit each target a distinct failure mode — minor noise, single-signal head-fakes, fast crashes, and post-exit whipsaw bounces respectively — rather than leaning on one filter to do everything.
3. **Core objective:** improve **risk-adjusted returns** by preserving capital during systemic failures rather than trying to time minor market tops.

---

### **System Architecture**
* **Automation:** Powered by **GitHub Actions**, which runs the script automatically after US market close (Tue–Sat 00:30 UTC).
* **Data Engine:** Uses `yfinance` to fetch reliable, real-time market data.
* **Notification:** Integrated with **Discord Webhooks** for instant, actionable trading recommendations.

---

### **Getting Started**
1. **Clone/Fork** this repository.
2. **Configure Secrets:** Navigate to `Settings` > `Secrets and variables` > `Actions` and add your `DISCORD_WEBHOOK` URL.
3. **Dependencies:** Install the required libraries with `pip install -r requirements.txt`.
4. **Automation:** The workflow file `.github/workflows/daily_check.yaml` is pre-configured to run automatically after every US trading day.

### **Risk Disclaimer**
This project is for educational and monitoring purposes only. Leveraged ETFs (such as TQQQ) are highly volatile instruments. The 200 SMA strategy is designed to mitigate long-term systemic risk but may face "whipsaw" losses during sideways or consolidating markets. Please assess your risk tolerance before executing real-world trades based on these signals.
