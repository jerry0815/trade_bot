"""
Multi-dimensional risk dashboard for trade_bot production strategies.

Evaluates the production configurations (D+A2 3x, C+A2 3x), leverage tiers
(2x QLD, 1x), low-risk variants, and Buy & Hold benchmarks on the revised
4-dimension risk framework (see backtest/risk_metrics.py and
docs/risk-dashboard-analysis-2026-12.md):

  1. Typical lived risk     : 5y rolling MDD median + DD vs Initial + dual-view
                              Top-N drawdowns (ATH underwater + local regimes)
  2. Pain-duration efficiency: Ulcer Index + UPI (raw & Martin Ratio excess Rf)
                              + time spent below -30% / -50% drawdown
  3. Endurance / holding    : longest recovery time + 5y loss prob / P5 CAGR
                              + whipsaw years (strategy < 0 while ^NDX 1x > 0)
  4. Short-term shock       : rolling 21-trading-day CVaR 5% (avoids calendar
                              month boundary splits) + worst 21d + days < -10%

Also runs era splits (1986-2009 / 2003-2026 / 2010-2026 / 2020-2026) and a
trailing-stop parameter fragility sweep across all 4 dimensions.

Usage:
    python backtest/risk_dashboard.py          # full report (~25s)
    python backtest/risk_dashboard.py --quick  # skip stop fragility grid

Writes markdown output to backtest/risk_dashboard_output.md and stdout.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from backtest.risk_metrics import (
    DEFAULT_REGIME_WINDOWS,
    blend_equity_curves,
    compute_risk_dashboard,
    era_cash_rate_series,
)
from backtest.strat_backtest import (
    Backtester,
    BuyAndHold,
    DualSignalAgreement,
    StagedExitDualSignal,
    get_cached_data,
    get_cached_signals,
)

OUTPUT_PATH = REPO_ROOT / "backtest" / "risk_dashboard_output.md"


def run_full_path(
    strategy,
    base_ticker: str = "^NDX",
    signal_ticker: str = "^GSPC",
    start_date: str = "1986-04-29",
    leverage: float = 3.0,
    expense_ratio: float = 0.0095,
    apply_tax: bool = False,
) -> dict:
    """Run Backtester continuously from start_date through the latest cached bar."""
    df_base = get_cached_data(base_ticker)
    last_dt = df_base.index[-1]
    start_dt = pd.to_datetime(start_date)
    span_years = (last_dt - start_dt).days / 365.25

    env = Backtester(
        base_ticker=base_ticker,
        signal_ticker=signal_ticker,
        start_date=start_date,
        period_years=int(np.floor(span_years)),
        leverage=leverage,
        expense_ratio=expense_ratio,
        initial_fund=10000,
        apply_tax=apply_tax,
        verbose=False,
    )
    env.end_dt = last_dt
    env.period_years = span_years
    res = env.run(strategy)
    if res is None:
        raise RuntimeError(f"Backtester returned None for {strategy.name}")
    return res


def build_core_configs() -> list[tuple]:
    """(label, strategy, base_ticker, signal_ticker, leverage, expense, apply_tax)."""
    a2_3x = dict(leverage=3.0, keep=1 / 3, hold=20)
    a2_25x = dict(leverage=2.5, keep=1 / 3, hold=20)
    a2_2x = dict(leverage=2.0, keep=1 / 3, hold=20)
    a2_1x = dict(leverage=1.0, keep=1 / 3, hold=20)
    return [
        (
            "D+A2 3x (tax-adv flagship)",
            StagedExitDualSignal(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                trailing_stop_pct=0.08, trailing_stop_cooldown_days=60, **a2_3x,
            ),
            "^NDX", "^GSPC", 3.0, 0.0095, False,
        ),
        (
            "D 3x (pre-A2)",
            DualSignalAgreement(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                trailing_stop_pct=0.08, trailing_stop_cooldown_days=60,
            ),
            "^NDX", "^GSPC", 3.0, 0.0095, False,
        ),
        (
            "C+A2 3x (taxable, pre-tax)",
            StagedExitDualSignal(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False, **a2_3x,
            ),
            "^NDX", "^GSPC", 3.0, 0.0095, False,
        ),
        (
            "C+A2 3x (taxable, after-tax)",
            StagedExitDualSignal(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False, **a2_3x,
            ),
            "^NDX", "^GSPC", 3.0, 0.0095, True,
        ),
        (
            "D+A2 3x (after-tax ref)",
            StagedExitDualSignal(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                trailing_stop_pct=0.08, trailing_stop_cooldown_days=60, **a2_3x,
            ),
            "^NDX", "^GSPC", 3.0, 0.0095, True,
        ),
        (
            "D+A2 2.5x (50%TQQQ+50%QLD)",
            StagedExitDualSignal(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                trailing_stop_pct=0.08, trailing_stop_cooldown_days=60, **a2_25x,
            ),
            "^NDX", "^GSPC", 2.5, 0.0095, False,
        ),
        (
            "C+A2 2.5x (after-tax)",
            StagedExitDualSignal(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False, **a2_25x,
            ),
            "^NDX", "^GSPC", 2.5, 0.0095, True,
        ),
        (
            "D+A2 2x (QLD tier)",
            StagedExitDualSignal(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                trailing_stop_pct=0.08, trailing_stop_cooldown_days=60, **a2_2x,
            ),
            "^NDX", "^GSPC", 2.0, 0.0095, False,
        ),
        (
            "C+A2 2x (after-tax)",
            StagedExitDualSignal(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False, **a2_2x,
            ),
            "^NDX", "^GSPC", 2.0, 0.0095, True,
        ),
        (
            "D+A2 1x (^NDX)",
            StagedExitDualSignal(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                trailing_stop_pct=0.08, trailing_stop_cooldown_days=60, **a2_1x,
            ),
            "^NDX", "^GSPC", 1.0, 0.0020, False,
        ),
        (
            "D 1x (^GSPC low-risk, cash)",
            DualSignalAgreement(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                trailing_stop_pct=0.08, trailing_stop_cooldown_days=60,
            ),
            "^GSPC", "^GSPC", 1.0, 0.0003, False,
        ),
        ("BH 1x (^NDX)", BuyAndHold(), "^NDX", "^NDX", 1.0, 0.0020, False),
        ("BH 1x (^GSPC)", BuyAndHold(), "^GSPC", "^GSPC", 1.0, 0.0003, False),
        ("BH 3x (TQQQ)", BuyAndHold(), "^NDX", "^NDX", 3.0, 0.0095, False),
    ]


def _fmt_pct(v: float, decimals: int = 1, signed: bool = False) -> str:
    if v is None or np.isnan(v):
        return "n/a"
    fmt = f"{{:{'+' if signed else ''}.{decimals}f}}%"
    return fmt.format(v)


def _fmt_num(v: float, decimals: int = 2) -> str:
    if v is None or np.isnan(v):
        return "n/a"
    return f"{v:.{decimals}f}"


def generate_report(start_date: str = "1986-04-29", quick: bool = False) -> str:
    ndx_raw = get_cached_data("^NDX")
    last_date_str = ndx_raw.index[-1].strftime("%Y-%m-%d")
    cash_rate = era_cash_rate_series(ndx_raw.index)

    configs = build_core_configs()
    eq_curves: dict[str, pd.Series] = {}
    for label, strat, base, sig, lev, exp, tax in configs:
        res = run_full_path(
            strat, base_ticker=base, signal_ticker=sig,
            start_date=start_date, leverage=lev, expense_ratio=exp, apply_tax=tax,
        )
        eq_curves[label] = res["equity_curve"]

    bench_ndx = eq_curves["BH 1x (^NDX)"]
    metrics: dict[str, dict] = {
        label: compute_risk_dashboard(eq, rf_series=cash_rate, benchmark_equity=bench_ndx)
        for label, eq in eq_curves.items()
    }

    lines: list[str] = [
        f"# Risk Dashboard Output ({start_date} -> {last_date_str})",
        "",
        "Generated by `python backtest/risk_dashboard.py`. Next-day-open execution via "
        "`backtest/strat_backtest.py` with era-accurate borrow rates and money-market cash yield.",
        "",
        "## 1. Full-History Revised 4-Dimension Risk Dashboard",
        "",
        "| Strategy | CAGR | Vol | Sharpe (rf=0 / ex) | MaxDD | Calmar | UI | UPI (rf=0 / ex) | CER g=2 / g=3 | MaxUW | DD>=30% / >=50% | 5y MDD Med | 5y Loss% / P5 | 21d CVaR5% (Worst) | mCVaR5% | Days<-10% |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    for label, m in metrics.items():
        r5 = m["rolling"][5]
        t = m["tail_risk"]
        lines.append(
            f"| {label} | {_fmt_pct(m['cagr_pct'])} | {_fmt_pct(m['ann_vol_pct'])} "
            f"| {_fmt_num(m['sharpe_rf0'])} / {_fmt_num(m['sharpe_excess'])} "
            f"| {_fmt_pct(m['max_dd_pct'])} | {_fmt_num(m['calmar'])} "
            f"| {_fmt_pct(m['ulcer_index_pct'])} | {_fmt_num(m['upi_rf0'])} / {_fmt_num(m['upi_excess'])} "
            f"| {_fmt_pct(m['cer_5y_g2'])} / {_fmt_pct(m['cer_5y_g3'])} "
            f"| {m['max_underwater_years']:.1f}y "
            f"| {m['pct_time_dd_ge30']:.1f}% / {m['pct_time_dd_ge50']:.1f}% "
            f"| {_fmt_pct(r5['mdd_median_pct'])} "
            f"| {r5['prob_loss_pct']:.1f}% / {_fmt_pct(r5['cagr_p05_pct'])} "
            f"| {_fmt_pct(t['roll21_cvar_pct'])} ({_fmt_pct(t['roll21_worst_pct'])}) "
            f"| {_fmt_pct(t['month_cvar_pct'])} "
            f"| {t['days_below_minus10']} |"
        )

    # Section 2A: Top-7 ATH underwater episodes
    focus_labels = [
        "D+A2 3x (tax-adv flagship)",
        "C+A2 3x (taxable, pre-tax)",
        "D+A2 2x (QLD tier)",
        "BH 1x (^NDX)",
        "BH 1x (^GSPC)",
    ]
    lines += [
        "",
        "## 2A. Top-7 ATH-to-ATH Underwater Episodes",
        "",
        "*Strict all-time-high recovery cycles. Note: a long underwater cycle (such as C+A2 2000-2013 or BH ^NDX 2000-2016) absorbs subsequent crashes like 2008 GFC — always read alongside Section 2B.*",
    ]
    for label in focus_labels:
        m = metrics[label]
        t = m["tail_risk"]
        lines += [
            "",
            f"### {label}",
            f"- Time underwater: {m['pct_time_underwater']:.1f}% | DD <= -20%: {m['pct_time_dd_ge20']:.1f}% | DD <= -30%: {m['pct_time_dd_ge30']:.1f}% | DD <= -50%: {m['pct_time_dd_ge50']:.1f}%",
            f"- Worst single day: {_fmt_pct(t['daily_worst_pct'])} ({t['daily_worst_date']}) | Daily CVaR 1%: {_fmt_pct(t['daily_cvar1_pct'])} | Days < -10%: {t['days_below_minus10']} | Days < -15%: {t['days_below_minus15']}",
            f"- Worst calendar month: {_fmt_pct(t['month_worst_pct'])} ({t['month_worst_date']}) | Worst rolling 21d: {_fmt_pct(t['roll21_worst_pct'])} ({t['roll21_worst_date']})",
            "",
            "| # | Depth | Peak | Trough | Recovery | Underwater |",
            "| :---: | ---: | :--- | :--- | :--- | ---: |",
        ]
        for rank, ep in enumerate(m["underwater_episodes"][:7], 1):
            rec = ep["recovery_date"].strftime("%Y-%m-%d") if ep["recovered"] else "UNRECOVERED"
            lines.append(
                f"| #{rank} | {_fmt_pct(ep['depth_pct'])} | {ep['peak_date'].strftime('%Y-%m-%d')} "
                f"| {ep['trough_date'].strftime('%Y-%m-%d')} | {rec} | {ep['total_underwater_years']:.2f}y ({ep['total_underwater_days']}d) |"
            )

    # Section 2B: Local peak-to-trough by named regime
    lines += [
        "",
        "## 2B. Local Peak-to-Trough Drawdowns by Market Regime",
        "",
        "*Independent of prior all-time highs — shows both classic crashes and sideways/V-turn chop regimes.*",
        "",
        "| Regime | " + " | ".join(focus_labels) + " |",
        "| :--- | " + " | ".join(["---:"] * len(focus_labels)) + " |",
    ]
    event_maps = {
        label: {ev["event"]: ev["depth_pct"] for ev in metrics[label]["local_events"]}
        for label in focus_labels
    }
    for ev_name, _s, _e in DEFAULT_REGIME_WINDOWS:
        cells = [_fmt_pct(event_maps[lbl].get(ev_name, float("nan"))) for lbl in focus_labels]
        lines.append(f"| {ev_name} | " + " | ".join(cells) + " |")

    # Section 3: Multi-horizon rolling endurance (1y / 3y / 5y / 10y)
    lines += [
        "",
        "## 3. Rolling Horizon Endurance (1y / 3y / 5y / 10y, Monthly-Stepped)",
        "",
        "| Strategy | Horizon | Windows | MDD Med / P10 / Worst | DD vs Init Med / P5 / Worst | Loss% | CAGR P5 / Med / Worst |",
        "| :--- | :---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    roll_labels = [
        "D+A2 3x (tax-adv flagship)",
        "C+A2 3x (taxable, after-tax)",
        "D+A2 2x (QLD tier)",
        "D 1x (^GSPC low-risk, cash)",
        "BH 1x (^NDX)",
        "BH 1x (^GSPC)",
    ]
    for label in roll_labels:
        for w in (1, 3, 5, 10):
            r = metrics[label]["rolling"][w]
            if r is None:
                continue
            lines.append(
                f"| {label} | {w}y | {r['n_windows']} "
                f"| {_fmt_pct(r['mdd_median_pct'])} / {_fmt_pct(r['mdd_p10_pct'])} / {_fmt_pct(r['mdd_worst_pct'])} "
                f"| {_fmt_pct(r['dd_vs_init_median_pct'])} / {_fmt_pct(r['dd_vs_init_p05_pct'])} / {_fmt_pct(r['dd_vs_init_worst_pct'])} "
                f"| {r['prob_loss_pct']:.1f}% "
                f"| {_fmt_pct(r['cagr_p05_pct'])} / {_fmt_pct(r['cagr_median_pct'])} / {_fmt_pct(r['cagr_worst_pct'])} |"
            )

    # Section 4: Era / Regime split
    eras = [
        ("1986-2009 (pre-TQQQ, incl. 87/00/08)", start_date, "2009-12-31"),
        ("2003-2026 (post-dotcom)", "2003-01-01", last_date_str),
        ("2010-2026 (live TQQQ era)", "2010-01-01", last_date_str),
        ("2020-2026 (recent high-rate & chop)", "2020-01-01", last_date_str),
    ]
    lines += [
        "",
        "## 4. Era Decomposition (Why UI/UPI Must Be Read By Regime)",
    ]
    for era_name, s_dt, e_dt in eras:
        lines += [
            "",
            f"### {era_name}",
            "",
            "| Strategy | CAGR | MaxDD | UI | UPI (rf=0 / ex) | MaxUW | 5y MDD Med | 5y Loss% / P5 | 21d CVaR5% |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for label in focus_labels:
            sub_eq = eq_curves[label].loc[s_dt:e_dt]
            m = compute_risk_dashboard(sub_eq, rf_series=cash_rate, rolling_years=(5,))
            r5 = m["rolling"][5]
            r5_mdd = _fmt_pct(r5["mdd_median_pct"]) if r5 else "n/a"
            r5_lp = f"{r5['prob_loss_pct']:.1f}% / {_fmt_pct(r5['cagr_p05_pct'])}" if r5 else "n/a"
            lines.append(
                f"| {label} | {_fmt_pct(m['cagr_pct'])} | {_fmt_pct(m['max_dd_pct'])} "
                f"| {_fmt_pct(m['ulcer_index_pct'])} | {_fmt_num(m['upi_rf0'])} / {_fmt_num(m['upi_excess'])} "
                f"| {m['max_underwater_years']:.1f}y | {r5_mdd} | {r5_lp} "
                f"| {_fmt_pct(m['tail_risk']['roll21_cvar_pct'])} |"
            )

    # Section 5: Stop fragility check on the 4-dimension dashboard
    if not quick:
        a2_3x = dict(leverage=3.0, keep=1 / 3, hold=20)
        stop_variants = [
            ("Stop 6% / 60d", 0.06, 60),
            ("Stop 7% / 60d", 0.07, 60),
            ("Stop 8% / 60d (prod)", 0.08, 60),
            ("Stop 9% / 60d", 0.09, 60),
            ("Stop 10% / 60d", 0.10, 60),
            ("Stop 8% / 20d", 0.08, 20),
            ("Stop 8% / 40d", 0.08, 40),
            ("Stop 8% / 90d", 0.08, 90),
            ("No Stop (C+A2)", None, 60),
        ]
        lines += [
            "",
            "## 5. Trailing-Stop Parameter Fragility (D+A2 3x, Pre-Tax)",
            "",
            "| Variant | CAGR | Sharpe (rf=0) | MaxDD | UI | UPI (rf=0 / ex) | MaxUW | 5y MDD Med | 5y Loss% / P5 | 21d CVaR5% |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for vname, sp, cd in stop_variants:
            strat = StagedExitDualSignal(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                trailing_stop_pct=sp, trailing_stop_cooldown_days=cd, **a2_3x,
            )
            res = run_full_path(
                strat, base_ticker="^NDX", signal_ticker="^GSPC",
                start_date=start_date, leverage=3.0, expense_ratio=0.0095, apply_tax=False,
            )
            m = compute_risk_dashboard(res["equity_curve"], rf_series=cash_rate, rolling_years=(5,))
            r5 = m["rolling"][5]
            lines.append(
                f"| {vname} | {_fmt_pct(m['cagr_pct'])} | {_fmt_num(m['sharpe_rf0'])} "
                f"| {_fmt_pct(m['max_dd_pct'])} | {_fmt_pct(m['ulcer_index_pct'])} "
                f"| {_fmt_num(m['upi_rf0'])} / {_fmt_num(m['upi_excess'])} "
                f"| {m['max_underwater_years']:.1f}y | {_fmt_pct(r5['mdd_median_pct'])} "
                f"| {r5['prob_loss_pct']:.1f}% / {_fmt_pct(r5['cagr_p05_pct'])} "
                f"| {_fmt_pct(m['tail_risk']['roll21_cvar_pct'])} |"
            )

    # Section 6: Whipsaw & recent calendar years
    ws_d = metrics["D+A2 3x (tax-adv flagship)"]["whipsaw"]
    ws_c = metrics["C+A2 3x (taxable, pre-tax)"]["whipsaw"]
    lines += [
        "",
        "## 6. Whipsaw & Calendar-Year Relative Pain (vs BH ^NDX 1x)",
        "",
        f"- **D+A2 3x**: {ws_d['negative_years']}/{ws_d['total_years']} negative calendar years; "
        f"**{ws_d['whipsaw_count']}/{ws_d['total_years']} ({ws_d['whipsaw_rate_pct']:.1f}%) whipsaw years** "
        "(strategy < 0% while ^NDX 1x > 0%): "
        + ", ".join(f"{r['year']} ({r['strategy_pct']:+.1f}% vs {r['benchmark_pct']:+.1f}%)" for r in ws_d["whipsaw_records"]),
        f"- **C+A2 3x (pre-tax)**: {ws_c['negative_years']}/{ws_c['total_years']} negative calendar years; "
        f"**{ws_c['whipsaw_count']}/{ws_c['total_years']} ({ws_c['whipsaw_rate_pct']:.1f}%) whipsaw years**.",
        "",
        "### Recent Calendar Years (2018-2026)",
        "",
        "| Year | D+A2 3x | C+A2 3x (pre-tax) | D+A2 2x | BH ^NDX 1x | BH ^GSPC 1x |",
        "| :---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    ann = pd.DataFrame({
        "D3": eq_curves["D+A2 3x (tax-adv flagship)"].resample("YE").last().pct_change() * 100.0,
        "C3": eq_curves["C+A2 3x (taxable, pre-tax)"].resample("YE").last().pct_change() * 100.0,
        "D2": eq_curves["D+A2 2x (QLD tier)"].resample("YE").last().pct_change() * 100.0,
        "NDX": eq_curves["BH 1x (^NDX)"].resample("YE").last().pct_change() * 100.0,
        "GSPC": eq_curves["BH 1x (^GSPC)"].resample("YE").last().pct_change() * 100.0,
    }).dropna()

    for dt, row in ann.loc["2018":].iterrows():
        lines.append(
            f"| {dt.year} | {_fmt_pct(row['D3'], signed=True)} | {_fmt_pct(row['C3'], signed=True)} "
            f"| {_fmt_pct(row['D2'], signed=True)} | {_fmt_pct(row['NDX'], signed=True)} "
            f"| {_fmt_pct(row['GSPC'], signed=True)} |"
        )

    # Section 7: Kelly / CRRA Leverage Frontier, 5% Rate Stress, and D/C Blends
    if not quick:
        lines += [
            "",
            "## 7. Risk-Reward Efficiency: Kelly Frontier, 5% Rate Stress & D/C Blends",
            "",
            "### 7A. Empirical Kelly / CRRA Leverage Frontier (D+A2, Historical BR vs Constant 5% BR)",
            "",
            "| Leverage | Hist CAGR | MaxDD | UI | UPI (ex) | CER g=2 | CER g=3 | 5% BR CAGR | 5% BR UPI (ex) |",
            "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        sig_s = get_cached_signals("^GSPC")
        d1 = StagedExitDualSignal(
            sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
            trailing_stop_pct=0.08, trailing_stop_cooldown_days=60,
            leverage=1.0, keep=1 / 3, hold=20,
        )
        sig_s, _ = d1.generate_signals(sig_s)
        df_r = get_cached_signals("^NDX")
        for c in ("Daily_Return_1x", "Open2Close", "Overnight_Return"):
            sig_s[c] = df_r[c]
        sig_s = sig_s.dropna(subset=["Daily_Return_1x"]).loc[start_date:last_date_str]
        frac = sig_s["a2_fraction"].to_numpy(dtype=float)

        for lev in (1.0, 1.5, 2.0, 2.25, 2.5, 2.75, 3.0, 3.5, 4.0):
            exp = 0.0020 if lev <= 1.0 else 0.0095
            st_lev = StagedExitDualSignal(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                trailing_stop_pct=0.08, trailing_stop_cooldown_days=60,
                leverage=lev, keep=1 / 3, hold=20,
            )
            eq_h = run_full_path(st_lev, "^NDX", "^GSPC", start_date, lev, exp, False)["equity_curve"]
            mh = compute_risk_dashboard(eq_h, rf_series=cash_rate, rolling_years=(5,))

            # Constant 5% borrow-rate stress path (cash earns 4%)
            new_L = frac * lev
            old_L = np.empty_like(new_L)
            old_L[0] = 0.0
            old_L[1:] = new_L[:-1]
            in_now = new_L > 0
            in_prev = old_L > 0
            ent = in_now & ~in_prev
            ext = ~in_now & in_prev
            gc = in_now & in_prev & (new_L != old_L)
            rate = 0.05
            drag_n = (((np.maximum(new_L - 1.0, 0.0)) * rate) + exp) / 252.0
            drag_o = (((np.maximum(old_L - 1.0, 0.0)) * rate) + exp) / 252.0
            cash_r = (rate * 0.8) / 252.0
            idle_n = np.maximum(1.0 - new_L, 0.0) * cash_r
            dr = np.where(in_now, sig_s["Daily_Return_1x"].values * new_L + idle_n - drag_n, cash_r)
            dr[ent] = sig_s["Open2Close"].values[ent] * new_L[ent] + idle_n[ent] - drag_n[ent]
            dr[ext] = sig_s["Overnight_Return"].values[ext] * old_L[ext] - drag_o[ext]
            dr[gc] = (
                sig_s["Overnight_Return"].values[gc] * old_L[gc]
                + sig_s["Open2Close"].values[gc] * new_L[gc]
                + idle_n[gc]
                - drag_n[gc]
            )
            eq_5 = pd.Series(10000.0 * np.cumprod(1.0 + dr), index=sig_s.index)
            m5 = compute_risk_dashboard(eq_5, rf_series=pd.Series(rate * 0.8, index=sig_s.index), rolling_years=(5,))

            lines.append(
                f"| {lev:.2f}x | {_fmt_pct(mh['cagr_pct'])} | {_fmt_pct(mh['max_dd_pct'])} "
                f"| {_fmt_pct(mh['ulcer_index_pct'])} | {_fmt_num(mh['upi_excess'])} "
                f"| {_fmt_pct(mh['cer_5y_g2'])} | {_fmt_pct(mh['cer_5y_g3'])} "
                f"| {_fmt_pct(m5['cagr_pct'])} | {_fmt_num(m5['upi_excess'])} |"
            )

        # 7B: 50/50 D+A2 & C+A2 Model-Diversified Blends (monthly rebalanced)
        eq_d3 = eq_curves["D+A2 3x (tax-adv flagship)"]
        eq_c3_pre = eq_curves["C+A2 3x (taxable, pre-tax)"]
        eq_c3_tax = eq_curves["C+A2 3x (taxable, after-tax)"]
        eq_d25 = eq_curves["D+A2 2.5x (50%TQQQ+50%QLD)"]
        eq_c25_tax = eq_curves["C+A2 2.5x (after-tax)"]
        eq_d2 = eq_curves["D+A2 2x (QLD tier)"]
        eq_c2_tax = eq_curves["C+A2 2x (after-tax)"]
        eq_c2_pre = run_full_path(
            StagedExitDualSignal(sma_window=200, atr_multiplier=2.5, t2_confirmation=False, leverage=2.0, keep=1 / 3, hold=20),
            "^NDX", "^GSPC", start_date, 2.0, 0.0095, False,
        )["equity_curve"]

        blends = [
            ("50/50 D+A2 & C+A2 (3.0x, pre-tax)", blend_equity_curves(eq_d3, eq_c3_pre, 0.5)),
            ("50/50 D(tax-adv) + C(taxable after-tax) (3.0x)", blend_equity_curves(eq_d3, eq_c3_tax, 0.5)),
            ("50/50 D(tax-adv) + C(taxable after-tax) (2.5x)", blend_equity_curves(eq_d25, eq_c25_tax, 0.5)),
            ("50/50 D(tax-adv) + C(taxable after-tax) (2.0x)", blend_equity_curves(eq_d2, eq_c2_tax, 0.5)),
            ("50/50 D+A2 & C+A2 (2.0x, pre-tax)", blend_equity_curves(eq_d2, eq_c2_pre, 0.5)),
        ]
        lines += [
            "",
            "### 7B. Model-Diversified 50/50 D/C Blends (Monthly Rebalanced)",
            "",
            "| Portfolio Blend | CAGR | Sharpe (ex) | MaxDD | UI | UPI (ex) | MaxUW | 5y MDD Med | 5y P5 | CER g=2 / g=3 | 2020-26 CAGR |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for bname, beq in blends:
            mb = compute_risk_dashboard(beq, rf_series=cash_rate, rolling_years=(5,))
            r5 = mb["rolling"][5]
            c20 = compute_risk_dashboard(beq.loc["2020-01-01":], rf_series=cash_rate, rolling_years=())["cagr_pct"]
            lines.append(
                f"| {bname} | {_fmt_pct(mb['cagr_pct'])} | {_fmt_num(mb['sharpe_excess'])} "
                f"| {_fmt_pct(mb['max_dd_pct'])} | {_fmt_pct(mb['ulcer_index_pct'])} "
                f"| {_fmt_num(mb['upi_excess'])} | {mb['max_underwater_years']:.1f}y "
                f"| {_fmt_pct(r5['mdd_median_pct'])} | {_fmt_pct(r5['cagr_p05_pct'])} "
                f"| {_fmt_pct(mb['cer_5y_g2'])} / {_fmt_pct(mb['cer_5y_g3'])} | {_fmt_pct(c20)} |"
            )

    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate the revised 4-dimension risk dashboard report.")
    ap.add_argument("--start", default="1986-04-29", help="Start date (default: 1986-04-29)")
    ap.add_argument("--quick", action="store_true", help="Skip the trailing-stop fragility grid")
    ap.add_argument("--out", type=Path, default=OUTPUT_PATH, help="Output markdown path")
    args = ap.parse_args(argv)

    report = generate_report(start_date=args.start, quick=args.quick)
    args.out.write_text(report, encoding="utf-8")
    print(report)
    print(f"Written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
