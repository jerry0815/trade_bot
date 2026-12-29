"""
Screen of mechanism-driven stop-loss alternatives to production D+A2 (8%/60d).

Tests 4 mechanism families designed to solve D's rigid 60-trading-day cooldown
whipsaw in V-shaped rebounds (2020-2026) and fixed-percentage volatility drift:

  - H1: Early unlock inside the 60d cooldown when ^GSPC reclaims prior peak,
        98% of peak, SMA50, or EMA20 (after a minimum cooldown floor).
  - H4: Pure structure-based cooldown (no 60d timer; wait until SMA50 or peak).
  - H2: Volatility-adaptive Chandelier ATR trailing stop (5x / 6x / 7x ATR).
  - H3: Gear-down stop (reduce to 1x or 1.5x during stop cooldown instead of 0%
        cash while the 200d dual-signal trend remains bullish).

Also compares against zero-new-parameter portfolio-level D/C model blends
(50/50 D+A2 & C+A2 at 3x, 2.5x, and 2x) and runs parameter-plateau checks
across stop widths {6, 7, 8, 9, 10}% to reject single-point overfitting.

Usage:
    python backtest/stop_alternatives_screen.py

Writes markdown output to backtest/stop_alternatives_screen_output.md and stdout.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from backtest.risk_dashboard import run_full_path
from backtest.risk_metrics import (
    blend_equity_curves,
    compute_risk_dashboard,
    era_cash_rate_series,
)
from backtest.strat_backtest import (
    BuyAndHold,
    DualSignalAgreement,
    StagedExitDualSignal,
    get_cached_data,
    get_cached_signals,
    partial_exit,
)

OUTPUT_PATH = REPO_ROOT / "backtest" / "stop_alternatives_screen_output.md"
START_DATE = "1986-04-29"


class CustomStopDualSignal(DualSignalAgreement):
    """Lookahead-free stop-loss test harness layered on DualSignalAgreement + A2."""

    def __init__(
        self,
        label: str,
        stop_mode: str,
        stop_param: float = 0.08,
        cooldown: int = 60,
        unlock_mode: str = "none",
        min_cd: int = 10,
        cooldown_gear: float = 0.0,
        a2_keep: float = 1 / 3,
        a2_hold: int = 20,
        leverage: float = 3.0,
    ):
        super().__init__(sma_window=200, atr_multiplier=2.5, t2_confirmation=False)
        self.name = label
        self.stop_mode = stop_mode        # 'pct' or 'atr'
        self.stop_param = stop_param      # e.g. 0.08 for pct, 6.0 for ATR multiple
        self.cooldown = cooldown          # max cooldown trading days
        self.unlock_mode = unlock_mode    # 'none', 'peak', 'peak98', 'sma50', 'ema20'
        self.min_cd = min_cd              # minimum days before early unlock can fire
        self.cooldown_gear = cooldown_gear  # fraction (0..1) held during stop cooldown
        self.a2_keep = a2_keep
        self.a2_hold = a2_hold
        self.leverage = leverage

    def _add_indicator_logic(self, df):
        df = super()._add_indicator_logic(df)  # execution-day trend in_market (shifted 1d)
        trend_in = df["in_market"].to_numpy(dtype=bool)

        gspc = get_cached_signals("^GSPC").reindex(df.index).ffill()
        price = gspc["Close"].to_numpy(dtype=float)
        atr = gspc["ATR"].to_numpy(dtype=float)
        sma50 = gspc["Close"].rolling(50).mean().to_numpy(dtype=float)
        ema20 = gspc["Close"].ewm(span=20, adjust=False).mean().to_numpy(dtype=float)

        n = len(df)
        out_in = np.zeros(n, dtype=bool)
        stopped_flag = np.zeros(n, dtype=bool)

        holding = False
        peak = 0.0
        cd_left = 0
        cd_elapsed = 0

        for i in range(n):
            t_in = trend_in[i]
            # Strictly prior close (lookahead-free)
            prev_p = price[i - 1] if i > 0 else price[0]
            prev_atr = atr[i - 1] if i > 0 else atr[0]
            prev_sma50 = sma50[i - 1] if i > 0 else sma50[0]
            prev_ema20 = ema20[i - 1] if i > 0 else ema20[0]

            if not t_in:
                holding = False
                peak = 0.0
                cd_left = 0
                cd_elapsed = 0
                out_in[i] = False
                continue

            if cd_left > 0:
                unlocked = False
                if cd_elapsed >= self.min_cd and not np.isnan(prev_p):
                    if self.unlock_mode == "peak" and prev_p >= peak:
                        unlocked = True
                    elif self.unlock_mode == "peak98" and prev_p >= peak * 0.98:
                        unlocked = True
                    elif self.unlock_mode == "sma50" and not np.isnan(prev_sma50) and prev_p > prev_sma50:
                        unlocked = True
                    elif self.unlock_mode == "ema20" and not np.isnan(prev_ema20) and prev_p > prev_ema20:
                        unlocked = True

                if unlocked:
                    cd_left = 0
                    cd_elapsed = 0
                    holding = True
                    peak = prev_p
                    out_in[i] = True
                else:
                    cd_left -= 1
                    cd_elapsed += 1
                    out_in[i] = False
                    stopped_flag[i] = True
                continue

            if not holding:
                holding = True
                peak = prev_p
                out_in[i] = True
            else:
                if prev_p > peak:
                    peak = prev_p
                breached = False
                if self.stop_mode == "pct":
                    breached = prev_p <= peak * (1.0 - self.stop_param)
                elif self.stop_mode == "atr":
                    breached = (not np.isnan(prev_atr)) and (prev_p <= peak - self.stop_param * prev_atr)

                if breached:
                    holding = False
                    cd_left = max(self.cooldown - 1, 0)
                    cd_elapsed = 1
                    out_in[i] = False
                    stopped_flag[i] = True
                else:
                    out_in[i] = True

        f_a2 = partial_exit(out_in, keep=self.a2_keep, hold=self.a2_hold)
        if self.cooldown_gear > 0.0:
            f = np.where(stopped_flag, np.maximum(f_a2, self.cooldown_gear), f_a2)
        else:
            f = f_a2

        df["target_leverage"] = self.leverage * f
        df["in_market"] = df["target_leverage"] > 0
        return df


def _row_md(label: str, eq: pd.Series, rf: pd.Series, bench: pd.Series, trades: int | str) -> str:
    m = compute_risk_dashboard(eq, rf_series=rf, benchmark_equity=bench, rolling_years=(5,))
    r5 = m["rolling"][5]
    c_86 = compute_risk_dashboard(eq.loc[START_DATE:"2009-12-31"], rf_series=rf, rolling_years=())["cagr_pct"]
    c_10 = compute_risk_dashboard(eq.loc["2010-01-01":], rf_series=rf, rolling_years=())["cagr_pct"]
    c_20 = compute_risk_dashboard(eq.loc["2020-01-01":], rf_series=rf, rolling_years=())["cagr_pct"]
    return (
        f"| {label} | {m['cagr_pct']:.1f}% | {m['sharpe_excess']:.2f} | {m['max_dd_pct']:.1f}% "
        f"| {m['ulcer_index_pct']:.1f}% | {m['upi_excess']:.2f} | {m['max_underwater_years']:.1f}y "
        f"| {r5['mdd_median_pct']:.1f}% | {r5['cagr_p05_pct']:.1f}% "
        f"| {m['cer_5y_g2']:.1f}% / {m['cer_5y_g3']:.1f}% "
        f"| {c_86:.1f}% / {c_10:.1f}% / {c_20:.1f}% | {trades} |"
    )


def generate_report() -> str:
    ndx_raw = get_cached_data("^NDX")
    last_date = ndx_raw.index[-1].strftime("%Y-%m-%d")
    rf = era_cash_rate_series(ndx_raw.index)
    bench = run_full_path(BuyAndHold(), "^NDX", "^NDX", START_DATE, 1.0, 0.0020, False)["equity_curve"]

    a2_3 = dict(leverage=3.0, keep=1 / 3, hold=20)
    a2_25 = dict(leverage=2.5, keep=1 / 3, hold=20)
    a2_2 = dict(leverage=2.0, keep=1 / 3, hold=20)

    candidates = [
        ("Baseline D+A2 (8%/60d)", StagedExitDualSignal(200, 2.5, False, 0.08, 60, **a2_3)),
        ("Baseline C+A2 (No Stop)", StagedExitDualSignal(200, 2.5, False, **a2_3)),
        ("H1a: 8%/60d + Reclaim Peak (min10)", CustomStopDualSignal("H1a", "pct", 0.08, 60, "peak", 10)),
        ("H1b: 8%/60d + Reclaim 98%Pk (min10)", CustomStopDualSignal("H1b", "pct", 0.08, 60, "peak98", 10)),
        ("H1c: 8%/60d + Reclaim SMA50 (min10)", CustomStopDualSignal("H1c", "pct", 0.08, 60, "sma50", 10)),
        ("H1d: 8%/60d + Reclaim SMA50 (min20)", CustomStopDualSignal("H1d", "pct", 0.08, 60, "sma50", 20)),
        ("H1e: 8%/60d + Reclaim EMA20 (min15)", CustomStopDualSignal("H1e", "pct", 0.08, 60, "ema20", 15)),
        ("H4a: 8% + Wait SMA50 (no 60d max)", CustomStopDualSignal("H4a", "pct", 0.08, 9999, "sma50", 10)),
        ("H4b: 8% + Wait Peak (no 60d max)", CustomStopDualSignal("H4b", "pct", 0.08, 9999, "peak", 10)),
        ("H2a: Chandelier 5xATR / 60d", CustomStopDualSignal("H2a", "atr", 5.0, 60, "none", 10)),
        ("H2b: Chandelier 6xATR / 60d", CustomStopDualSignal("H2b", "atr", 6.0, 60, "none", 10)),
        ("H2c: Chandelier 7xATR / 60d", CustomStopDualSignal("H2c", "atr", 7.0, 60, "none", 10)),
        ("H2d: Chandelier 6xATR + SMA50(m10)", CustomStopDualSignal("H2d", "atr", 6.0, 60, "sma50", 10)),
        ("H3a: 8%/60d Gear->1x (1/3) in CD", CustomStopDualSignal("H3a", "pct", 0.08, 60, "none", 10, cooldown_gear=1 / 3)),
        ("H3b: 8%/60d Gear->1.5x (1/2) in CD", CustomStopDualSignal("H3b", "pct", 0.08, 60, "none", 10, cooldown_gear=0.5)),
        ("H3c: 8% Gear->1x + SMA50(m10)", CustomStopDualSignal("H3c", "pct", 0.08, 60, "sma50", 10, cooldown_gear=1 / 3)),
    ]

    hdr = "| Candidate | CAGR | Sharpe(ex) | MaxDD | UI | UPI(ex) | MaxUW | 5y MDD Med | 5y P5 | CER g=2 / g=3 | 86-09 / 10-26 / 20-26 | Trades |"
    sep = "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    lines = [
        f"# Stop-Loss Alternatives Screen ({START_DATE} -> {last_date})",
        "",
        "Generated by `python backtest/stop_alternatives_screen.py` (3x ^NDX, pre-tax, next-day-open execution).",
        "",
        "## 1. Single-Rule Stop Alternatives vs D+A2 (Negative Finding)",
        "",
        hdr,
        sep,
    ]

    saved_eqs: dict[str, pd.Series] = {}
    for lbl, st in candidates:
        res = run_full_path(st, "^NDX", "^GSPC", START_DATE, 3.0, 0.0095, False)
        saved_eqs[lbl] = res["equity_curve"]
        lines.append(_row_md(lbl, res["equity_curve"], rf, bench, res["total_trades"]))

    # Section 2: Parameter plateau check for H1c (SMA50 unlock) & H3a (Gear->1x)
    lines += [
        "",
        "## 2. Parameter-Plateau Check (Rejecting Fragile Single Points)",
        "",
        hdr,
        sep,
    ]
    for pct in (0.06, 0.07, 0.08, 0.09, 0.10):
        st = CustomStopDualSignal(f"H1c_{pct}", "pct", pct, 60, "sma50", 10)
        res = run_full_path(st, "^NDX", "^GSPC", START_DATE, 3.0, 0.0095, False)
        lines.append(_row_md(f"H1c plateau: {pct*100:.0f}% + SMA50(m10)", res["equity_curve"], rf, bench, res["total_trades"]))
    for pct in (0.06, 0.07, 0.08, 0.09, 0.10):
        st = CustomStopDualSignal(f"H3a_{pct}", "pct", pct, 60, "none", 10, cooldown_gear=1 / 3)
        res = run_full_path(st, "^NDX", "^GSPC", START_DATE, 3.0, 0.0095, False)
        lines.append(_row_md(f"H3a plateau: {pct*100:.0f}%/60d Gear->1x", res["equity_curve"], rf, bench, res["total_trades"]))

    # Section 3: Zero-new-parameter D/C Model Blends & 2.5x/2x Leverage Tiers
    eq_d3 = saved_eqs["Baseline D+A2 (8%/60d)"]
    eq_c3 = saved_eqs["Baseline C+A2 (No Stop)"]
    eq_d25 = run_full_path(StagedExitDualSignal(200, 2.5, False, 0.08, 60, **a2_25), "^NDX", "^GSPC", START_DATE, 2.5, 0.0095, False)["equity_curve"]
    eq_c25 = run_full_path(StagedExitDualSignal(200, 2.5, False, **a2_25), "^NDX", "^GSPC", START_DATE, 2.5, 0.0095, False)["equity_curve"]
    eq_d2 = run_full_path(StagedExitDualSignal(200, 2.5, False, 0.08, 60, **a2_2), "^NDX", "^GSPC", START_DATE, 2.0, 0.0095, False)["equity_curve"]
    eq_c2 = run_full_path(StagedExitDualSignal(200, 2.5, False, **a2_2), "^NDX", "^GSPC", START_DATE, 2.0, 0.0095, False)["equity_curve"]

    blends = [
        ("50/50 D+A2 & C+A2 (3.0x, pre-tax)", blend_equity_curves(eq_d3, eq_c3, 0.5)),
        ("D+A2 2.5x (50% TQQQ + 50% QLD)", eq_d25),
        ("50/50 D+A2 & C+A2 (2.5x, pre-tax)", blend_equity_curves(eq_d25, eq_c25, 0.5)),
        ("D+A2 2.0x (100% QLD)", eq_d2),
        ("50/50 D+A2 & C+A2 (2.0x, pre-tax)", blend_equity_curves(eq_d2, eq_c2, 0.5)),
    ]
    lines += [
        "",
        "## 3. Zero-New-Parameter Alternative: D/C Model Blend & 2.0x-2.5x Tiers",
        "",
        hdr,
        sep,
    ]
    for lbl, eq in blends:
        lines.append(_row_md(lbl, eq, rf, bench, "blend"))

    return "\n".join(lines) + "\n"


def main() -> int:
    report = generate_report()
    OUTPUT_PATH.write_text(report, encoding="utf-8")
    print(report)
    print(f"Written to {OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
