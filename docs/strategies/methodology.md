# Backtesting Methodology

[← Back to README](../../README.md)

All strategy results in the strategy docs are produced by rolling 26-year backtests stepped forward **monthly** from the earliest available data through the latest valid start date (2000-07). This eliminates timing luck and exposes strategies to every major market regime — the Dot-com crash, 2008 Financial Crisis, COVID crash, and the 2022 rate-shock bear market.

**Key engine features:**
- **Next-day open execution** — orders execute at the following day's open, not the signal day's close
- **Accurate TWR annualisation** — computed from actual trading days, not configured period years
- **Historical borrow rates** — leverage drag uses era-accurate interest rates (4%–9% depending on decade)
- **Cash yield** — idle cash earns 80% of the prevailing borrow rate (money-market proxy)
- **Parallel computation** — all rolling windows run concurrently via `ThreadPoolExecutor`

**Two drawdown metrics** (both reported in the rolling tables):
- **Worst DD** — the deepest **peak-to-trough** decline (trough ÷ the strategy's own *running peak* − 1). Measures giving back accumulated *paper gains*.
- **Worst DD vs Init** — the deepest dip below the **initial $10,000** (lowest equity ÷ *starting capital* − 1; 0 means a window never went below the money put in). Measures losing your *own principal*. For a strategy that has compounded a lot, Worst DD can be far deeper than Worst DD vs Init — the difference is gains-given-back vs. principal-lost. The gap is near-zero for setups whose worst window starts right before a crash (no gains banked yet — pure sequence risk).

**Backtest Parameters:**
- Rolling period: **26 years** per window
- Initial investment: **$10,000 lump sum** (no DCA)
- Tax: **not applied** (pre-tax returns), except where a strategy doc explicitly states after-tax results (see [Tax Treatment](tax-treatment.md))

## The overlapping-window caveat

The rolling suites use monthly-stepped windows (typically 172–181 per table) that share nearly all their history with their neighbors, so the window count is much less independent evidence than the raw number suggests. Individual strategy docs restate this caveat where it matters most.

## Standard Risk Evaluation Framework (4-Dimension Dashboard)

Single-point MaxDD and Calmar Ratio can be dominated by one historical event (such as the 2000 dot-com crash) while hiding recurring medium-term pain, whipsaw years, or parameter fragility. When comparing new strategies or changes in this repo, evaluate them on the **revised 4-dimension risk dashboard** implemented in [`backtest/risk_metrics.py`](../../backtest/risk_metrics.py) and [`backtest/risk_dashboard.py`](../../backtest/risk_dashboard.py) (full findings in [risk-dashboard-analysis-2026-12.md](../risk-dashboard-analysis-2026-12.md)):

1. **Typical lived risk** — rolling 5-year MDD median + rolling 5-year `DD vs Initial` (principal loss) + **dual-view Top-N drawdowns** (both strict ATH-to-ATH underwater cycles and local peak-to-trough declines across named crash/sideways regimes, because multi-year underwater stretches like 2000–2013 swallow subsequent crashes such as 2008 GFC in strict ATH mode).
2. **Pain-duration efficiency** — Ulcer Index (RMS of daily percentage drawdowns) + **Martin Ratio** `(CAGR − Rf) / UI` (alongside raw `CAGR / UI`) + fraction of trading days spent at `DD ≤ −30%` and `≤ −50%`. Always inspect by **era split** (e.g. 1986–2009 vs 2010–2026 vs 2020–2026), because Ulcer Index's squared time integral is itself sensitive to one decade-long underwater event.
3. **Endurance / holding limit** — longest recovery duration (max underwater years) + rolling 5-year loss probability and P5 annualized CAGR + **whipsaw years** (calendar years where the strategy loses money while unleveraged `^NDX` is positive).
4. **Short-term extreme shock** — **rolling 21-trading-day CVaR 5%** and worst 21-day drop (immune to calendar-month boundary splits such as Feb 19–Mar 20, 2020), alongside calendar-month CVaR 5% and extreme single-day counts (`< −10%` / `< −15%`).

Pair the dashboard with three structural & utility checks before adopting any change:
- **Risk-reward utility (`crra_cer_annual_pct` & Kelly frontier)** — evaluate empirical 5-year CRRA Certainty Equivalent Return across risk-aversion tiers ($\gamma = 2$ aggressive vs $\gamma = 3$ rational long-term) and constant-rate borrow sensitivity (e.g. 5% BR) to verify marginal risk is compensated rather than sitting on the flat Kelly top.
- **Parameter-plateau check** across neighboring thresholds (catching cliffs such as the `8% → 10%` stop drop-off or fragile cooldown gear-downs, as in [`backtest/stop_alternatives_screen.py`](../../backtest/stop_alternatives_screen.py)).
- **Stationary-bootstrap tail simulation** ([`backtest/bootstrap_tail_risk.py`](../../backtest/bootstrap_tail_risk.py)) to inspect P5/P95 synthetic drawdown, Ulcer Index, and underwater duration under re-ordered historical regimes.

