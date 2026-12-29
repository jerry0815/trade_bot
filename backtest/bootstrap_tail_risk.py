"""
Stationary-bootstrap tail-risk analysis (Politis & Romano, 1994) for trade_bot.

Resamples each strategy's realized daily returns using geometrically-distributed
block lengths (expected length calibrated to real crisis cadence, not an
arbitrary fixed window) to build many synthetic 26-year equity paths, then
reports the simulated distribution of:
  - Max Drawdown (%)
  - Ulcer Index (%)
  - Longest Underwater Duration (years)
  - Annualized TWR / CAGR (%)

Why stationary bootstrap and not fixed-length blocks: an earlier fixed
60-day-block version of this script produced a badly biased result. With
110 fixed 60-day blocks per 26-year path, and crash-window days making up
~13% of history, each synthetic path drew ~14 blocks touching a real
crisis on average — but any actual 26-year stretch of history has only
ever contained 2-4 major crises. The stationary bootstrap's EXPECTED_BLOCK_LENGTH
is calibrated (see calibrate_expected_block_length()) so the average number
of crisis-touching blocks per synthetic path matches that real-world rate,
not to eliminate resampling variety altogether.

Caveat (by design, not a bug): this resamples each strategy's already-realized
daily returns, which already bake in real historical entry/exit timing. It
shows what a different ORDERING/COMBINATION of the return regimes the strategy
has actually experienced could look like — it does NOT re-simulate how the
strategy would react to a genuinely different price history.

Run manually:
    python backtest/bootstrap_tail_risk.py
    python backtest/bootstrap_tail_risk.py --sims 500   # quick check

Writes markdown summary to backtest/bootstrap_tail_risk_output.md and stdout.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
from backtest.strat_backtest import (
    Backtester,
    SMATrendFollowing,
    StagedExitDualSignal,
    get_cached_data,
)

OUTPUT_PATH = REPO_ROOT / "backtest" / "bootstrap_tail_risk_output.md"

TRADING_DAYS_PER_YEAR = 252
HORIZON_YEARS = 26
HORIZON_DAYS = HORIZON_YEARS * TRADING_DAYS_PER_YEAR
N_SIMULATIONS = 2000
SEED = 20260728            # fixed seed for reproducibility
TARGET_CRASH_BLOCKS_PER_PATH = 3.0  # real 26-year windows contain ~2-4 major crises

# Known major crisis windows, used only to (a) calibrate the expected block
# length and (b) report how well-calibrated the result turned out to be —
# NOT used to bias which days get resampled.
CRISIS_WINDOWS = [
    ("Black Monday 1987",    "1987-08-25", "1987-12-04"),
    ("Dot-com crash",        "2000-03-24", "2002-10-09"),
    ("2008 GFC",             "2007-10-09", "2009-03-09"),
    ("COVID crash",          "2020-02-19", "2020-03-23"),
    ("2022 rate-shock bear", "2022-01-03", "2022-10-12"),
]


def build_strategies(include_legacy: bool = False) -> list[tuple]:
    """(label, strategy, leverage, expense_ratio, apply_tax)."""
    a2_3x = dict(leverage=3.0, keep=1 / 3, hold=20)
    a2_2x = dict(leverage=2.0, keep=1 / 3, hold=20)
    configs = [
        (
            "D+A2 3x (tax-adv flagship)",
            StagedExitDualSignal(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                trailing_stop_pct=0.08, trailing_stop_cooldown_days=60, **a2_3x,
            ),
            3.0, 0.0095, False,
        ),
        (
            "C+A2 3x (taxable, pre-tax)",
            StagedExitDualSignal(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False, **a2_3x,
            ),
            3.0, 0.0095, False,
        ),
        (
            "C+A2 3x (taxable, after-tax)",
            StagedExitDualSignal(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False, **a2_3x,
            ),
            3.0, 0.0095, True,
        ),
        (
            "D+A2 2x (QLD tier)",
            StagedExitDualSignal(
                sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                trailing_stop_pct=0.08, trailing_stop_cooldown_days=60, **a2_2x,
            ),
            2.0, 0.0095, False,
        ),
    ]
    if include_legacy:
        configs.append((
            "A (legacy SMA+T+2, 3x)",
            SMATrendFollowing(sma_window=200, atr_multiplier=2.5, t2_confirmation=True),
            3.0, 0.0095, False,
        ))
    return configs


def get_realized_daily_returns(
    strategy=None,
    leverage: float = 3.0,
    expense_ratio: float = 0.0095,
    apply_tax: bool = False,
    start_date: str = "1986-04-29",
):
    """Runs the strategy once over the longest available history and
    returns its realized daily % return series (derived from the engine's
    own equity curve, not reimplemented), plus a same-length boolean mask
    marking which days fall inside a known crisis window, and actual max DD."""
    if strategy is None:
        strategy = StagedExitDualSignal(
            sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
            trailing_stop_pct=0.08, trailing_stop_cooldown_days=60,
            leverage=leverage, keep=1 / 3, hold=20,
        )
    df_base = get_cached_data("^NDX")
    last_dt = df_base.index[-1]
    span_years = (last_dt - pd.to_datetime(start_date)).days / 365.25

    env = Backtester(
        base_ticker="^NDX", signal_ticker="^GSPC", start_date=start_date,
        period_years=int(np.floor(span_years)), leverage=leverage,
        expense_ratio=expense_ratio, initial_fund=10000, apply_tax=apply_tax,
        verbose=False,
    )
    env.end_dt = last_dt
    env.period_years = span_years
    res = env.run(strategy)
    equity = res["equity_curve"]
    daily_returns = equity.pct_change().dropna()

    crisis_mask = pd.Series(False, index=daily_returns.index)
    for _, start, end in CRISIS_WINDOWS:
        crisis_mask.loc[start:end] = True

    return daily_returns.values, crisis_mask.values, float(res["max_drawdown"]), last_dt.strftime("%Y-%m-%d")


def calibrate_expected_block_length(n_available, crisis_density, target_crash_blocks, horizon_days):
    """Picks the geometric distribution's expected block length so that the
    average number of crisis-touching blocks per synthetic path matches
    TARGET_CRASH_BLOCKS_PER_PATH, by direct search rather than a closed-form
    approximation."""
    rng = np.random.default_rng(SEED - 1)  # separate stream from the main simulation
    candidate_lengths = [100, 200, 300, 500, 750, 1000, 1500, 2000, 3000]
    best_length, best_diff, best_avg_touches = candidate_lengths[0], float("inf"), 0.0

    for L in candidate_lengths:
        p = 1.0 / L
        touches = []
        for _ in range(200):  # small calibration sample, not the full N_SIMULATIONS
            days_built = 0
            crash_block_count = 0
            while days_built < horizon_days:
                block_len = min(rng.geometric(p), horizon_days - days_built)
                start = rng.integers(0, n_available)
                idx = (np.arange(start, start + block_len)) % n_available
                if crisis_density[idx].any():
                    crash_block_count += 1
                days_built += block_len
            touches.append(crash_block_count)
        avg_touches = float(np.mean(touches))
        diff = abs(avg_touches - target_crash_blocks)
        if diff < best_diff:
            best_diff, best_length, best_avg_touches = diff, L, avg_touches

    return best_length, best_avg_touches


def stationary_bootstrap_path(daily_returns, target_length, expected_block_length, rng):
    """One synthetic path via Politis-Romano stationary bootstrap: block
    lengths are geometrically distributed (mean = expected_block_length),
    start positions uniform random, circular wraparound at series end."""
    n = len(daily_returns)
    p = 1.0 / expected_block_length
    blocks = []
    days_built = 0
    while days_built < target_length:
        block_len = min(rng.geometric(p), target_length - days_built)
        start = rng.integers(0, n)
        idx = (np.arange(start, start + block_len)) % n
        blocks.append(daily_returns[idx])
        days_built += block_len
    return np.concatenate(blocks)[:target_length]


def _max_underwater_days(drawdown: np.ndarray) -> int:
    """Longest consecutive streak where drawdown < 0 (in trading days)."""
    uw = drawdown < 0.0
    if not uw.any():
        return 0
    # Vectorized run-length encoding for True runs
    padded = np.concatenate(([False], uw, [False]))
    changes = np.diff(padded.astype(np.int8))
    starts = np.where(changes == 1)[0]
    ends = np.where(changes == -1)[0]
    return int((ends - starts).max()) if starts.size else 0


def run_simulations(daily_returns, n_simulations, horizon_days, expected_block_length, seed):
    rng = np.random.default_rng(seed)
    results = []
    for _ in range(n_simulations):
        path_returns = stationary_bootstrap_path(daily_returns, horizon_days, expected_block_length, rng)

        equity = 10000.0 * np.cumprod(1.0 + path_returns)
        running_peak = np.maximum.accumulate(equity)
        drawdown = (equity - running_peak) / running_peak  # <= 0
        max_dd = float(drawdown.min() * 100.0)
        ulcer_idx = float(np.sqrt(np.mean((drawdown * 100.0) ** 2)))
        max_uw_years = _max_underwater_days(drawdown) / TRADING_DAYS_PER_YEAR

        total_growth = float(equity[-1] / 10000.0)
        twr = float((total_growth ** (TRADING_DAYS_PER_YEAR / horizon_days) - 1.0) * 100.0)

        results.append({
            "max_drawdown": max_dd,
            "ulcer_index": ulcer_idx,
            "max_uw_years": max_uw_years,
            "twr": twr,
        })
    return pd.DataFrame(results)


def generate_report(n_simulations: int = N_SIMULATIONS, include_legacy: bool = False) -> str:
    configs = build_strategies(include_legacy=include_legacy)
    # Calibrate expected block length once from the shared crisis calendar
    first_ret, crisis_mask, _dd0, last_date = get_realized_daily_returns(
        configs[0][1], leverage=configs[0][2], expense_ratio=configs[0][3], apply_tax=configs[0][4],
    )
    n_available = len(first_ret)
    expected_block_length, achieved_avg = calibrate_expected_block_length(
        n_available, crisis_mask, TARGET_CRASH_BLOCKS_PER_PATH, HORIZON_DAYS,
    )

    lines = [
        f"# Stationary-Bootstrap Tail-Risk Report (1986-04-29 -> {last_date})",
        "",
        f"Generated by `python backtest/bootstrap_tail_risk.py` ({n_simulations:,} synthetic {HORIZON_YEARS}-year paths per strategy, Politis-Romano stationary bootstrap, seed={SEED}).",
        "",
        f"- **Source pool**: {n_available:,} realized daily returns ({int(crisis_mask.sum()):,} days / {crisis_mask.mean()*100:.1f}% inside known crisis windows)",
        f"- **Calibrated expected block length**: {expected_block_length} trading days (~{expected_block_length / TRADING_DAYS_PER_YEAR:.1f} years) -> achieves ~{achieved_avg:.2f} crisis-touching blocks per {HORIZON_YEARS}-year path (target: {TARGET_CRASH_BLOCKS_PER_PATH:.1f})",
        "",
        "## Summary Distribution Across Production Strategies",
        "",
        "| Strategy | Actual MDD | Sim MDD P50 / P10 / P5 / Worst | P(MDD < -70%) / P(< -80%) | Sim UI P50 / P95 | Sim MaxUW P50 / P95 | Sim TWR P5 / P50 / P95 |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    detail_sections: list[str] = []
    for label, strat, lev, exp, tax in configs:
        daily_returns, _mask, actual_mdd, _last = get_realized_daily_returns(
            strat, leverage=lev, expense_ratio=exp, apply_tax=tax,
        )
        sim_df = run_simulations(daily_returns, n_simulations, HORIZON_DAYS, expected_block_length, SEED)
        dd = sim_df["max_drawdown"]
        ui = sim_df["ulcer_index"]
        uw = sim_df["max_uw_years"]
        twr = sim_df["twr"]

        p_lt70 = float((dd < -70.0).mean() * 100.0)
        p_lt80 = float((dd < -80.0).mean() * 100.0)
        p_worse_hist = float((dd < actual_mdd).mean() * 100.0)

        lines.append(
            f"| {label} | {actual_mdd:.1f}% "
            f"| {dd.quantile(0.50):.1f}% / {dd.quantile(0.10):.1f}% / {dd.quantile(0.05):.1f}% / {dd.min():.1f}% "
            f"| {p_lt70:.1f}% / {p_lt80:.1f}% "
            f"| {ui.quantile(0.50):.1f}% / {ui.quantile(0.95):.1f}% "
            f"| {uw.quantile(0.50):.1f}y / {uw.quantile(0.95):.1f}y "
            f"| {twr.quantile(0.05):.1f}% / {twr.quantile(0.50):.1f}% / {twr.quantile(0.95):.1f}% |"
        )

        detail_sections += [
            f"### {label}",
            f"- Historical worst MDD: **{actual_mdd:.2f}%** — **{p_worse_hist:.1f}%** of simulated {HORIZON_YEARS}-year paths experienced a deeper drawdown than history.",
            f"- Simulated MDD quantiles: P1={dd.quantile(0.01):.1f}%, P5={dd.quantile(0.05):.1f}%, P10={dd.quantile(0.10):.1f}%, P25={dd.quantile(0.25):.1f}%, P50={dd.quantile(0.50):.1f}%, P75={dd.quantile(0.75):.1f}%, P90={dd.quantile(0.90):.1f}%",
            f"- Simulated Ulcer Index quantiles: P50={ui.quantile(0.50):.1f}%, P75={ui.quantile(0.75):.1f}%, P90={ui.quantile(0.90):.1f}%, P95={ui.quantile(0.95):.1f}%",
            f"- Simulated Max Underwater quantiles: P50={uw.quantile(0.50):.1f}y, P75={uw.quantile(0.75):.1f}y, P90={uw.quantile(0.90):.1f}y, P95={uw.quantile(0.95):.1f}y",
            f"- Simulated TWR quantiles: P5={twr.quantile(0.05):.1f}%, P10={twr.quantile(0.10):.1f}%, P25={twr.quantile(0.25):.1f}%, P50={twr.quantile(0.50):.1f}%, P75={twr.quantile(0.75):.1f}%, P95={twr.quantile(0.95):.1f}%",
            "",
        ]

    lines += ["", "## Per-Strategy Quantile Details", ""] + detail_sections
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Stationary-bootstrap tail-risk analysis for production strategies.")
    ap.add_argument("--sims", type=int, default=N_SIMULATIONS, help=f"Number of synthetic paths (default: {N_SIMULATIONS})")
    ap.add_argument("--include-legacy", action="store_true", help="Also include legacy single-signal A (SMA+T+2)")
    ap.add_argument("--out", type=Path, default=OUTPUT_PATH, help="Output markdown path")
    args = ap.parse_args(argv)

    report = generate_report(n_simulations=args.sims, include_legacy=args.include_legacy)
    args.out.write_text(report, encoding="utf-8")
    print(report)
    print(f"Written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
