"""A2 staged-exit analysis: C / C+A2 / D / D+A2 plus exit/entry variants.

Configs (3x ^NDX, 0.95% expense, S&P 500 as the Backtester signal ticker so
df['Close'] = ^GSPC and D's trailing stop tracks ^GSPC, same as
combined_system_comparison / rolling_window_sweep):

  C   DualSignalAgreement(sma_window=200, atr_multiplier=2.5, t2_confirmation=False)
  D   C + trailing_stop_pct=0.08, trailing_stop_cooldown_days=60
  +A2 StagedExitDualSignal: on an exit keep 1/3 for up to 20 trading days,
      buy back to full if the signal re-enters inside the window, sell the
      remaining 1/3 on day 20 otherwise.

Variants (defined in THIS analysis; see docs/staged-exit-analysis-2026-12.md):

  A1   keep 1/2 for 20 days                     (A-class, time-based remainder)
  Akh  keep x hold grid around A2               (robustness)
  B5 / B10  keep 1/3, no time limit; sell the remainder only when the lagged
       ^GSPC close is 5% / 10% below its close on the exit-signal day
       (price-confirmed exit), or buy back on re-entry   (B-class)
  N1   day >= 20: keep the 1/3 while neutral; sell on the first day the dual
       SELL signal (both indices below their lower ATR band) is active
  N2   day >= 20: if neutral extend once by 20 days (sell on day 40), sell
       earlier if the dual SELL signal is active
  N3   day >= 20: keep while neutral AND ^GSPC above its SMA200; sell on a
       dual SELL signal or ^GSPC close < SMA200
  E    staged entry: from cash enter 1/3 -> 2/3 (day 5) -> full (day 10)
  E+A2 staged entry + A2 exit

Metrics:
  - YTD 2026 (2026-01-02 -> latest bar), lump sum, total return + max DD
  - 10-year rolling windows, monthly starts (warmup_aware_start_dates, same
    as rolling_window_sweep.py): avg / median / worst CAGR (TWR), pre- and
    after-tax (engine apply_tax), avg Sharpe, worst DD
  - one continuous run 1990-01-02 -> latest: Sharpe (rf=0, daily, sqrt 252),
    CAGR, max DD, trades per year
  - trades per year: every exposure-changing transaction (full entry, sell
    2/3, buy back, sell remaining 1/3, full exit) counted from the per-day
    exposure fraction; also entries-from-cash ("round trips") per year,
    which is what the engine's total_trades counts
  - lot-level tax correction (C-based only): the engine taxes only a full
    exit (exposure -> 0); a partial sale is untaxed and, if bought back,
    never taxed. lot_tax_run() re-simulates each window with FIFO tax lots,
    taxing every sale (ST 25% / LT 15%, net loss carried forward) and
    reports the corrected after-tax CAGR next to the engine's.

No engine changes: variants are DualSignalAgreement subclasses that emit
target_leverage; portfolio math is Backtester._run_portfolio_math.

Run:
    python backtest/staged_exit_analysis.py            # full report
    python backtest/staged_exit_analysis.py --quick    # headline rows only
Writes backtest/staged_exit_analysis_output.md.
"""
import argparse
import sys
import time
import warnings
from collections import deque
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
from backtest.strat_backtest import (  # noqa: E402
    Backtester, DualSignalAgreement, StagedExitDualSignal, get_cached_signals,
    warmup_aware_start_dates, TAX_LONG_TERM_RATE, TAX_SHORT_TERM_RATE,
)
from backtest.dynamic_leverage_screen import sharpe_from_equity  # noqa: E402

OUTPUT_PATH = REPO_ROOT / "backtest" / "staged_exit_analysis_output.md"

LEVERAGE = 3.0
EXPENSE = 0.0095
INITIAL = 10000
ROLL_YEARS = 10
YTD_BASE = "2025-12-31"   # calendar YTD: measured from the 2025 year-end close
YTD_START = "2026-01-02"  # alt: lump sum bought at the first 2026 open
LONG_START = "1990-01-02"
BASE_KW = dict(sma_window=200, atr_multiplier=2.5, t2_confirmation=False)
STOP_KW = dict(trailing_stop_pct=0.08, trailing_stop_cooldown_days=60)

# Expected numbers from the user's other session (data through 2026-12-01).
EXPECTED = {
    "C":    dict(ytd=-30, roll=26.3, sharpe=0.67, tpy=0.7),
    "C+A2": dict(ytd=-21, roll=27.2, sharpe=0.69, tpy=1.1),
    "D":    dict(ytd=-34, roll=26.5, sharpe=0.64, tpy=1.4),
    "D+A2": dict(ytd=-23, roll=28.6, sharpe=0.68, tpy=2.1),
}


# ---------------------------------------------------------------------------
# Exposure rules
# ---------------------------------------------------------------------------
def staged_exposure(base, ctx, keep=1/3, hold=20, remainder="time",
                    drop=0.05, entry_step=None):
    """Maps the execution-day base in_market series to an exposure fraction.

    remainder (when to sell the kept fraction, k = day inside the window,
    day 0 = exit day):
      "time"     sell on k == hold (A2 / A1 / grid)
      "n1"       k >= hold and dual SELL active
      "n2"       k >= hold and (dual SELL active or k >= 2*hold)
      "n3"       k >= hold and (dual SELL active or ^GSPC < SMA200)
      "price"    k >= 1 and lagged ^GSPC <= ref * (1 - drop), no time limit
    Re-entry (base True) while partial always buys back to full at once.
    entry_step: if set, a fresh entry from cash ramps 1/3 -> 2/3 -> 1 every
    entry_step days (rebuys from a partial hold are not ramped).
    keep=0 reproduces the base signal (or a pure staged-entry variant).
    """
    sell_x = ctx["sell_exec"]
    below = ctx["gspc_below_sma_exec"]
    px = ctx["gspc_lag"]
    n = len(base)
    out = np.zeros(n)
    CASH, FULL, PART, RAMP = 0, 1, 2, 3
    state, cur, k, ref, j = CASH, 0.0, -1, 0, 0
    for i in range(n):
        if base[i]:
            if state in (FULL, PART):
                state, cur = FULL, 1.0
            elif state == CASH:
                if entry_step:
                    state, j, cur = RAMP, 0, 1 / 3
                else:
                    state, cur = FULL, 1.0
            else:  # RAMP
                j += 1
                cur = min(1.0, (1 + j // entry_step) / 3)
                if cur >= 1.0:
                    state, cur = FULL, 1.0
        else:
            if state in (FULL, RAMP):
                if keep > 0:
                    state, k, ref, cur = PART, 0, i, min(keep, cur)
                else:
                    state, cur = CASH, 0.0
            elif state == PART:
                k += 1
                if remainder == "time":
                    sell = k >= hold
                elif remainder == "n1":
                    sell = k >= hold and sell_x[i]
                elif remainder == "n2":
                    sell = k >= hold and (sell_x[i] or k >= 2 * hold)
                elif remainder == "n3":
                    sell = k >= hold and (sell_x[i] or below[i])
                elif remainder == "price":
                    sell = px[i] <= px[ref] * (1 - drop)
                else:
                    raise ValueError(remainder)
                if sell:
                    state, cur = CASH, 0.0
            else:
                cur = 0.0
        out[i] = cur
    return out


class VariantDualSignal(DualSignalAgreement):
    """Dual-signal (C, or D with stop) with a staged_exposure() rule on top."""

    def __init__(self, label, stop=False, **rule_kw):
        kw = dict(BASE_KW, **(STOP_KW if stop else {}))
        super().__init__(**kw)
        self.rule_kw = rule_kw
        self.name = f"{label} | {self.name}"

    def _context(self, df):
        ndx_bull, ndx_bear = self._trend_state("^NDX")
        gspc_bull, gspc_bear = self._trend_state("^GSPC")
        al = lambda s: s.reindex(df.index).ffill().fillna(False).astype(bool)  # noqa: E731
        sell = al(ndx_bear) & al(gspc_bear)
        g = get_cached_signals("^GSPC")
        gclose = g["Close"].reindex(df.index).ffill()
        gbelow = (g["Close"] < g["SMA"]).reindex(df.index).ffill().fillna(False)
        # Execution-day alignment: a close-t observation acts at the t+1 open.
        return {
            "sell_exec": sell.shift(1, fill_value=False).to_numpy(bool),
            "gspc_below_sma_exec": gbelow.astype(bool).shift(1, fill_value=False).to_numpy(bool),
            "gspc_lag": gclose.shift(1).bfill().to_numpy(float),
        }

    def _add_indicator_logic(self, df):
        df = super()._add_indicator_logic(df)
        base = df["in_market"].to_numpy(bool)
        f = staged_exposure(base, self._context(df), **self.rule_kw)
        df["base_in_market"] = df["in_market"].copy()
        df["frac"] = f
        df["target_leverage"] = LEVERAGE * f
        df["in_market"] = df["target_leverage"] > 0
        return df


def make_variants(full=True):
    """[(key, family, strategy)] -- family 'C' or 'D' decides the tax view."""
    out = []
    for fam, stop in (("C", False), ("D", True)):
        kw = dict(BASE_KW, **(STOP_KW if stop else {}))
        out.append((fam, fam, DualSignalAgreement(**kw)))
        out.append((f"{fam}+A2", fam, StagedExitDualSignal(leverage=LEVERAGE, keep=1/3, hold=20, **kw)))
        if not full:
            continue
        V = lambda lab, **r: (f"{fam}+{lab}", fam, VariantDualSignal(lab, stop=stop, **r))  # noqa: E731
        out += [
            V("A1", keep=1/2, hold=20),
            V("B5", keep=1/3, remainder="price", drop=0.05),
            V("B10", keep=1/3, remainder="price", drop=0.10),
            V("N1", keep=1/3, hold=20, remainder="n1"),
            V("N2", keep=1/3, hold=20, remainder="n2"),
            V("N3", keep=1/3, hold=20, remainder="n3"),
            V("E", keep=0, entry_step=5),
            V("E+A2", keep=1/3, hold=20, entry_step=5),
        ]
    return out


def make_grid():
    out = []
    for fam, stop in (("C", False), ("D", True)):
        for keep in (1/4, 1/3, 1/2):
            for hold in (10, 20, 40):
                lab = f"k{keep:.2f}/h{hold}"
                out.append((f"{fam}+{lab}", fam,
                            VariantDualSignal(lab, stop=stop, keep=keep, hold=hold)))
    return out


# ---------------------------------------------------------------------------
# Data prep (mirrors Backtester.run steps 1-2, once per strategy)
# ---------------------------------------------------------------------------
def prep(strat):
    df = get_cached_signals("^GSPC")
    df, _ = strat.generate_signals(df)
    ret = get_cached_signals("^NDX")
    for col in ["Daily_Return_1x", "Open2Close", "Overnight_Return"]:
        df[col] = ret[col]
    df = df.dropna(subset=["Daily_Return_1x"])
    if "target_leverage" in df.columns:
        df["frac"] = df["target_leverage"] / LEVERAGE
    else:
        df["frac"] = df["in_market"].astype(float)
    return df


def window(df, start, years=None, strict=True):
    start = pd.Timestamp(start)
    if years is None:
        return df[df.index >= start]
    end = start + pd.DateOffset(years=years)
    w = df[(df.index >= start) & (df.index <= end)]
    if w.empty:
        return None
    if strict and (w.index.max() - w.index.min()).days < (end - start).days * 0.98:
        return None
    return w


ENV = {
    tax: Backtester(base_ticker="^NDX", signal_ticker="^GSPC", leverage=LEVERAGE,
                    expense_ratio=EXPENSE, initial_fund=INITIAL, apply_tax=tax,
                    verbose=False)
    for tax in (False, True)
}


def engine(w, tax):
    return ENV[tax]._run_portfolio_math(w)


def trade_counts(frac):
    """Exposure-changing transactions inside a slice. The slice starts in
    cash (the engine enters at day 0's open if frac[0] > 0)."""
    f = np.round(np.asarray(frac, float), 9)
    prev = np.concatenate([[0.0], f[:-1]])
    ch = f != prev
    entry = ch & (prev == 0)
    exit_ = ch & (f == 0)
    down = ch & (f < prev) & (f > 0)
    up = ch & (f > prev) & (prev > 0)
    # buy-back from a kept remainder straight to full (a staged-entry ramp
    # step is at most +1/3, so it is excluded by the jump-size test)
    rebuy = up & (f == 1.0) & (f - prev > 0.34)
    return dict(all=int(ch.sum()), entry=int(entry.sum()), exit=int(exit_.sum()),
                down=int(down.sum()), up=int(up.sum()), rebuy=int(rebuy.sum()))


def years_of(w):
    return (w.index[-1] - w.index[0]).days / 365.25


# ---------------------------------------------------------------------------
# Lot-level tax model (independent portfolio model, for the tax-bias estimate)
# ---------------------------------------------------------------------------
def lot_tax_run(w, mode="lot"):
    """Re-simulates one slice holding units of a 3x NAV plus cash.

    mode="none":   no tax
    mode="engine": engine convention -- tax only when exposure goes to 0,
                   on (V - V at entry from cash), rate by days since that
                   entry, losses discarded
    mode="lot":    every sale realizes gains FIFO per lot (ST 25% <=365d,
                   LT 15%), net losses carried forward against later gains

    Holdings drift between gear changes (real units), unlike the engine's
    constant-leverage-on-total-value model, so absolute levels differ a
    little from the engine; use (engine-mode minus lot-mode) as the bias.
    Returns (cagr_pct, maxdd_pct, final_value).
    """
    f = w["frac"].to_numpy(float)
    ret = np.nan_to_num(w["Daily_Return_1x"].to_numpy(float))
    ovn = np.nan_to_num(w["Overnight_Return"].to_numpy(float))
    br = w["BR"].to_numpy(float)
    dates = w.index
    day_no = (dates - dates[0]).days.to_numpy()
    drag3 = ((LEVERAGE - 1) * br + EXPENSE) / 252
    cash_r = br * 0.8 / 252

    nav, units, cash = 1.0, 0.0, float(INITIAL)
    lots = deque()  # [units, basis, day_no]
    carry = 0.0     # loss carryforward (positive number)
    basis_v, entry_d = 0.0, 0
    prev_f = 0.0
    peak, maxdd = cash, 0.0
    for i in range(len(f)):
        p_open = nav * (1 + LEVERAGE * ovn[i])
        if f[i] != prev_f:
            hold_val = units * p_open
            v_open = hold_val + cash
            if mode == "engine" and prev_f == 0:
                basis_v, entry_d = v_open, day_no[i]
            target = f[i] * v_open
            if target < hold_val - 1e-9:
                sell_u = units if f[i] == 0 else (hold_val - target) / p_open
                cash += sell_u * p_open
                units -= sell_u
                if mode == "lot":
                    st = lt = 0.0
                    rem = sell_u
                    while rem > 1e-12 and lots:
                        lu, lb, ld = lots[0]
                        take = min(lu, rem)
                        gain = take * p_open - lb * take / lu
                        if day_no[i] - ld > 365:
                            lt += gain
                        else:
                            st += gain
                        if take >= lu - 1e-12:
                            lots.popleft()
                        else:
                            lots[0] = [lu - take, lb * (lu - take) / lu, ld]
                        rem -= take
                    # net ST/LT, then apply the carried loss (ST first)
                    if st < 0:
                        lt += st; st = 0.0
                    if lt < 0:
                        st += lt; lt = 0.0
                    if st + lt <= 0:
                        carry += -(st + lt)
                    else:
                        use = min(carry, st); st -= use; carry -= use
                        use = min(carry, lt); lt -= use; carry -= use
                        cash -= st * TAX_SHORT_TERM_RATE + lt * TAX_LONG_TERM_RATE
                if f[i] == 0:
                    units = 0.0
                    lots.clear()
                    if mode == "engine":
                        gain = cash - basis_v
                        if gain > 0:
                            rate = TAX_LONG_TERM_RATE if day_no[i] - entry_d > 365 else TAX_SHORT_TERM_RATE
                            cash -= gain * rate
            elif target > hold_val + 1e-9:
                buy = target - hold_val
                u = buy / p_open
                units += u
                cash -= buy
                lots.append([u, buy, day_no[i]])
            prev_f = f[i]
        nav *= 1 + LEVERAGE * ret[i] - drag3[i]
        cash *= 1 + cash_r[i]
        v = units * nav + cash
        if v > peak:
            peak = v
        dd = v / peak - 1
        if dd < maxdd:
            maxdd = dd
    cagr = ((v / INITIAL) ** (252 / len(f)) - 1) * 100
    return cagr, maxdd * 100, v


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------
def evaluate(key, fam, strat, starts, lot=False):
    t0 = time.time()
    df = prep(strat)
    r = {"key": key, "fam": fam, "name": strat.name}

    # YTD 2026. Primary = calendar YTD from the 2025-12-31 close (position as
    # held at year end, so the 2026-01-02 overnight gap counts). Alt = lump
    # sum bought at the 2026-01-02 open (misses that gap).
    w = window(df, YTD_BASE)
    for tax in (False, True):
        eq = engine(w, tax)["equity_curve"]
        sfx = "_at" if tax else ""
        r["ytd" + sfx] = (eq.iloc[-1] / eq.iloc[0] - 1) * 100
        r["ytd_dd" + sfx] = float((eq / eq.cummax() - 1).min() * 100)
    w = window(df, YTD_START)
    res = engine(w, False)
    r["ytd_open"] = (res["final_value"] / INITIAL - 1) * 100
    r["ytd_frac_now"] = float(w["frac"].iloc[-1])
    r["ytd_trades"] = trade_counts(w["frac"])["all"]

    # Continuous 1990 -> latest
    w = window(df, LONG_START)
    yrs = years_of(w)
    for tax in (False, True):
        res = engine(w, tax)
        sfx = "_at" if tax else ""
        r["sharpe" + sfx] = sharpe_from_equity(res["equity_curve"])
        r["cagr90" + sfx] = res["strategy_twr"]
        r["dd90" + sfx] = res["max_drawdown"]
    tc = trade_counts(w["frac"])
    r["tpy"] = tc["all"] / yrs
    r["rt_py"] = tc["entry"] / yrs
    r["buys_py"] = (tc["entry"] + tc["up"]) / yrs
    r["rebuys90"] = tc["rebuy"]
    r["tc90"] = tc
    r["avg_expo90"] = float(w["frac"].mean())
    if lot:
        r["lot90_eng"] = lot_tax_run(w, "engine")[0]
        r["lot90_lot"] = lot_tax_run(w, "lot")[0]

    # 10-year rolling
    rows = []
    for s in starts:
        w = window(df, s, ROLL_YEARS)
        if w is None:
            continue
        row = {"start": s}
        for tax in (False, True):
            res = engine(w, tax)
            sfx = "_at" if tax else ""
            row["twr" + sfx] = res["strategy_twr"]
            row["dd" + sfx] = res["max_drawdown"]
            if not tax:
                row["sharpe"] = sharpe_from_equity(res["equity_curve"])
        tc = trade_counts(w["frac"])
        y = years_of(w)
        row["tpy"] = tc["all"] / y
        row["rt_py"] = tc["entry"] / y
        row["rebuy"] = tc["rebuy"]
        row["down"] = tc["down"]
        if lot:
            row["lot_none"] = lot_tax_run(w, "none")[0]
            row["lot_eng"] = lot_tax_run(w, "engine")[0]
            row["lot_lot"] = lot_tax_run(w, "lot")[0]
        rows.append(row)
    roll = pd.DataFrame(rows)
    r["n_win"] = len(roll)
    r["win_first"], r["win_last"] = roll["start"].min(), roll["start"].max()
    for c in ("twr", "twr_at"):
        r[f"{c}_avg"] = roll[c].mean()
        r[f"{c}_med"] = roll[c].median()
        r[f"{c}_min"] = roll[c].min()
    r["roll_dd_min"] = roll["dd"].min()
    r["roll_dd_mean"] = roll["dd"].mean()
    r["roll_sharpe"] = roll["sharpe"].mean()
    r["roll_tpy"] = roll["tpy"].mean()
    r["roll_rt_py"] = roll["rt_py"].mean()
    r["roll_rebuy"] = roll["rebuy"].mean()
    r["roll_down"] = roll["down"].mean()
    r["roll_win_rebuy_share"] = (roll["rebuy"] > 0).mean()
    if lot:
        for c in ("lot_none", "lot_eng", "lot_lot"):
            r[f"{c}_avg"] = roll[c].mean()
            r[f"{c}_min"] = roll[c].min()
    r["roll_df"] = roll
    print(f"  {key:<10} done in {time.time() - t0:5.1f}s "
          f"(ytd {r['ytd']:+.1f}%, roll pre {r['twr_avg']:.2f}% / after {r['twr_at_avg']:.2f}%)",
          flush=True)
    return r


def exit_followthrough(df_base, hold=20):
    """For each full exit of a base (non-A2) config since 1990: ^NDX 1x
    return from the exit-day open (where A2 sells 2/3) to the day-`hold`
    open (where A2 sells the last 1/3), i.e. what the kept 1/3 earns."""
    w = window(df_base, LONG_START)
    f = w["frac"].to_numpy()
    prev = np.concatenate([[0.0], f[:-1]])
    exits = np.where((f == 0) & (prev > 0))[0]
    close = (1 + np.nan_to_num(w["Daily_Return_1x"].to_numpy())).cumprod()
    open_px = close / (1 + np.nan_to_num(w["Open2Close"].to_numpy()))
    rows = []
    for e in exits:
        if e + hold >= len(close):
            continue
        reent = bool((f[e + 1:e + hold] > 0).any())
        rows.append((w.index[e], open_px[e + hold] / open_px[e] - 1, reent))
    r = np.array([x[1] for x in rows])
    return {"n": len(rows), "mean": r.mean() * 100, "median": np.median(r) * 100,
            "pos": (r > 0).mean() * 100, "reentries": sum(x[2] for x in rows),
            "rows": rows}


def entry_speed_stats(df_base):
    """^NDX 1x return over the first 5/10/20 trading days after each entry
    from cash (base C signal, 1990->), vs the unconditional average."""
    w = window(df_base, LONG_START)
    f = w["frac"].to_numpy()
    prev = np.concatenate([[0.0], f[:-1]])
    entries = np.where((f > 0) & (prev == 0))[0][1:]  # skip the run's day-0 entry
    close = (1 + np.nan_to_num(w["Daily_Return_1x"].to_numpy())).cumprod()
    open_px = close / (1 + np.nan_to_num(w["Open2Close"].to_numpy()))
    out = {"n": len(entries)}
    for h in (5, 10, 20, 60):
        rs = [close[e + h - 1] / open_px[e] - 1 for e in entries if e + h - 1 < len(close)]
        out[f"post{h}"] = np.mean(rs) * 100
        # unconditional h-day ^NDX return, same horizon
        r_all = close[h:] / close[:-h] - 1
        out[f"uncond{h}"] = np.mean(r_all) * 100
    return out


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def pct(x, d=1, sign=False):
    return f"{x:+.{d}f}%" if sign else f"{x:.{d}f}%"


def render(results, grid, entry_stats, data_end, starts, follow=None):
    by = {r["key"]: r for r in results}
    L = []
    n_win = results[0]["n_win"]
    L.append(f"# A2 staged-exit analysis (data through {data_end.date()})\n")
    L.append(f"3x ^NDX, expense {EXPENSE:.2%}, ^GSPC signal ticker; "
             f"10-yr rolling = {n_win} monthly windows "
             f"({results[0]['win_first'].date()} - {results[0]['win_last'].date()} starts). "
             f"Long run = {LONG_START} -> {data_end.date()}.\n")

    L.append("## Headline (vs user's expected, data through 2026-12-01)\n")
    L.append("| Config | YTD 2026 | (exp) | YTD maxDD | 10y avg CAGR pre-tax | 10y avg after-tax "
             "| (exp; D pre / C after) | Sharpe 1990- | (exp) | Trades/yr (all) | Round trips/yr "
             "| Buys/yr | (exp) |")
    L.append("| :-- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |")
    for k in ("C", "C+A2", "D", "D+A2"):
        r, e = by[k], EXPECTED[k]
        L.append(f"| {k} | {pct(r['ytd'], 1, True)} | {e['ytd']:+d}% | {pct(r['ytd_dd'])} "
                 f"| {pct(r['twr_avg'], 2)} | {pct(r['twr_at_avg'], 2)} | {e['roll']:.1f}% "
                 f"| {r['sharpe']:.2f} | {e['sharpe']:.2f} | {r['tpy']:.2f} | {r['rt_py']:.2f} "
                 f"| {r['buys_py']:.2f} | {e['tpy']:.1f} |")
    L.append("")
    L.append("YTD = calendar YTD from the 2025-12-31 close to the latest close (lump sum, pre-tax). "
             "Alt (lump sum bought at the 2026-01-02 open): " + ", ".join(
                 f"{k} {pct(by[k]['ytd_open'], 1, True)}" for k in ("C", "C+A2", "D", "D+A2")) + ".\n")
    L.append("Trades/yr (all) = every exposure change (entry, sell 2/3, buy back, sell 1/3, "
             "exit) over the 1990- run; Round trips/yr = entries from cash (= engine "
             "total_trades); Buys/yr = entries + buy-backs.\n")

    L.append("## All variants\n")
    L.append("Primary metric: D-family pre-tax, C-family after-tax (engine tax model).\n")
    L.append("| Variant | YTD 2026 | 10y avg pre | 10y avg after | 10y worst (primary) | 10y med (primary) "
             "| 10y worst DD | 10y avg Sharpe | Sharpe 1990- | CAGR 1990- | maxDD 1990- "
             "| Trades/yr | Round trips/yr | Avg exposure |")
    L.append("| :-- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |")
    for r in results:
        prim = "twr" if r["fam"] == "D" else "twr_at"
        L.append(f"| {r['key']} | {pct(r['ytd'], 1, True)} | {pct(r['twr_avg'], 2)} "
                 f"| {pct(r['twr_at_avg'], 2)} | {pct(r[prim + '_min'], 1)} | {pct(r[prim + '_med'], 2)} "
                 f"| {pct(r['roll_dd_min'])} | {r['roll_sharpe']:.2f} | {r['sharpe']:.2f} "
                 f"| {pct(r['cagr90'], 2)} | {pct(r['dd90'])} | {r['tpy']:.2f} | {r['rt_py']:.2f} "
                 f"| {r['avg_expo90']:.2f} |")
    L.append("")

    if grid:
        L.append("## keep x hold grid (A-class robustness)\n")
        L.append("| Variant | 10y avg pre | 10y avg after | 10y worst (primary) | Sharpe 1990- | maxDD 1990- | Trades/yr |")
        L.append("| :-- | --: | --: | --: | --: | --: | --: |")
        for r in grid:
            prim = "twr" if r["fam"] == "D" else "twr_at"
            L.append(f"| {r['key']} | {pct(r['twr_avg'], 2)} | {pct(r['twr_at_avg'], 2)} "
                     f"| {pct(r[prim + '_min'], 1)} | {r['sharpe']:.2f} | {pct(r['dd90'])} | {r['tpy']:.2f} |")
        L.append("")

    lots = [r for r in results if "lot_lot_avg" in r]
    if lots:
        L.append("## Tax-bias check (C family, lot-level model)\n")
        L.append("Independent re-simulation (real units + cash). 'engine-style' taxes only full "
                 "exits on the whole gain (the engine's rule); 'lot' taxes every sale FIFO "
                 "with loss carryforward. Bias = engine-style minus lot.\n")
        L.append("| Variant | Engine after-tax (10y avg) | Model pre-tax | Model engine-style | Model lot | "
                 "Bias (pp) | Corrected = engine - bias | 1990- engine-style CAGR | 1990- lot CAGR "
                 "| Avg buy-backs / 10y window | Windows with >=1 buy-back | Avg partial sales / window |")
        L.append("| :-- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |")
        for r in lots:
            bias = r["lot_eng_avg"] - r["lot_lot_avg"]
            L.append(f"| {r['key']} | {pct(r['twr_at_avg'], 2)} | {pct(r['lot_none_avg'], 2)} "
                     f"| {pct(r['lot_eng_avg'], 2)} | {pct(r['lot_lot_avg'], 2)} | {bias:+.2f} "
                     f"| {pct(r['twr_at_avg'] - bias, 2)} | {pct(r['lot90_eng'], 2)} | {pct(r['lot90_lot'], 2)} "
                     f"| {r['roll_rebuy']:.2f} | {r['roll_win_rebuy_share'] * 100:.0f}% | {r['roll_down']:.2f} |")
        L.append("")

    if follow:
        L.append("## What the kept 1/3 earns (exit day open -> day-20 open, ^NDX 1x)\n")
        L.append("| Base | Exits since 1990 | Mean | Median | % positive | Re-entries inside 20d |")
        L.append("| :-- | --: | --: | --: | --: | --: |")
        for k, fo in follow.items():
            L.append(f"| {k} | {fo['n']} | {pct(fo['mean'], 2, True)} | {pct(fo['median'], 2, True)} "
                     f"| {fo['pos']:.0f}% | {fo['reentries']} |")
        L.append("")
        for k, fo in follow.items():
            L.append(f"{k} exits: " + "; ".join(
                f"{d.date()} {x * 100:+.1f}%{' (re-entry)' if re else ''}" for d, x, re in fo["rows"]))
            L.append("")

    if entry_stats:
        es = entry_stats
        L.append("## Entry speed (why staged entry hurts)\n")
        L.append(f"Mean ^NDX 1x return from the entry-day open, over {es['n']} C entries since 1990, "
                 "vs the unconditional mean over the same horizon:\n")
        L.append("| Horizon | After entry | Unconditional |")
        L.append("| :-- | --: | --: |")
        for h in (5, 10, 20, 60):
            L.append(f"| {h}d | {pct(es[f'post{h}'], 2, True)} | {pct(es[f'uncond{h}'], 2, True)} |")
        L.append("")

    L.append("## Trade-count breakdown, 1990- run\n")
    L.append("| Variant | entries from cash | full exits | partial sells | partial / ramp buys | of which buy-backs to full | all |")
    L.append("| :-- | --: | --: | --: | --: | --: | --: |")
    for r in results:
        t = r["tc90"]
        L.append(f"| {r['key']} | {t['entry']} | {t['exit']} | {t['down']} | {t['up']} | {t['rebuy']} | {t['all']} |")
    L.append("")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quick", action="store_true", help="headline 4 configs only")
    ap.add_argument("--no-grid", action="store_true")
    args = ap.parse_args()
    warnings.filterwarnings("ignore")

    get_cached_signals("^GSPC")
    get_cached_signals("^NDX")
    data_end = get_cached_signals("^NDX").index[-1]
    starts = warmup_aware_start_dates(["^NDX", "^GSPC"], ROLL_YEARS)
    print(f"Data through {data_end.date()}; {len(starts)} candidate 10-yr windows")

    # Sanity: the generic rule with keep=1/3, hold=20 must equal the engine's A2.
    for stop in (False, True):
        kw = dict(BASE_KW, **(STOP_KW if stop else {}))
        a = prep(StagedExitDualSignal(leverage=LEVERAGE, **kw))["frac"].to_numpy()
        b = prep(VariantDualSignal("A2chk", stop=stop, keep=1/3, hold=20))["frac"].to_numpy()
        assert np.allclose(a, b), "generic staged_exposure != StagedExitDualSignal"

    results = [evaluate(k, fam, s, starts, lot=(fam == "C"))
               for k, fam, s in make_variants(full=not args.quick)]
    grid = []
    if not args.quick and not args.no_grid:
        print("keep x hold grid ...")
        grid = [evaluate(k, fam, s, starts) for k, fam, s in make_grid()]
    entry_stats = entry_speed_stats(prep(DualSignalAgreement(**BASE_KW)))
    follow = {
        "C": exit_followthrough(prep(DualSignalAgreement(**BASE_KW))),
        "D": exit_followthrough(prep(DualSignalAgreement(**BASE_KW, **STOP_KW))),
    }

    out = render(results, grid, entry_stats, data_end, starts, follow)
    print("\n" + out)
    OUTPUT_PATH.write_text(out + "\n", encoding="utf-8")
    print(f"\nWritten to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
