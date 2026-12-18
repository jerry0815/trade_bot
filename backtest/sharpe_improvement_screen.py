"""Sharpe-improvement screen for the production dual-signal 3x NDX strategy (D).

Question: is there a long-term strategy / indicator change that lifts D's Sharpe
while keeping CAGR >= 20%?

Three families are screened against D (dual-signal + GSPC 8%/60d stop) and C (no stop):

  1. Signal tweaks      -- VIX gate / VIX gear-down, multi-lookback ensembles,
                           credit-spread (BAA-10Y) filter, stop-parameter sensitivity.
  2. Out-of-market sleeve -- hold long Treasuries (VUSTX) instead of cash while D
                           is out, optionally only when bonds have +126d momentum.
  3. Permanent diversifier -- a fixed bond (and, 2005+, gold) slice, monthly
                           rebalanced, alongside the D sleeve.

The NDX sleeve runs through the production Backtester (next-day-open execution,
era borrow rates, 0.95% fee, cash at 0.8 x BR). Extra sleeves are combined at the
daily-return level: leveraged sleeves pay (L-1) x BR + 0.95% fee; monthly rebalance.

Data: data/VUSTX.csv (Vanguard Long-Term Treasury fund, total return, 1986+),
data/GC=F.csv (gold futures, 2000+), data/BAA10Y.csv (FRED Moody's Baa - 10y
spread, 1986+). Screen only: pre-tax, single-path + 10y rolling windows.

Run:
    python backtest/sharpe_improvement_screen.py
"""
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
from backtest.strat_backtest import (  # noqa: E402
    Backtester, BaseStrategy, SMATrendFollowing, get_cached_signals,
)

warnings.filterwarnings("ignore")
DATA = REPO_ROOT / "data"
OUTPUT_PATH = REPO_ROOT / "backtest" / "sharpe_improvement_screen_output.md"
FEE = 0.0095

GSPC = get_cached_signals("^GSPC")
NDX = get_cached_signals("^NDX")
IDX = GSPC.index
BR = GSPC["BR"]
CASH = BR * 0.8 / 252


def load_px(name, col="Adj Close"):
    df = pd.read_csv(DATA / f"{name}.csv", index_col=0, parse_dates=True)
    return pd.to_numeric(df[col], errors="coerce").dropna()


def load_fred(name):
    df = pd.read_csv(DATA / f"{name}.csv", index_col=0, parse_dates=True)
    return pd.to_numeric(df.iloc[:, 0], errors="coerce").dropna()


# --------------------------------------------------------------------------
# Signals (execution-day columns: use info through the prior close only)
# --------------------------------------------------------------------------
def band_state(ticker, sma=200, atr=2.5):
    d = get_cached_signals(ticker)
    s = d["Close"].rolling(sma).mean()
    bull = (d["Close"] > s + d["ATR"] * atr).reindex(IDX).ffill().fillna(False)
    bear = (d["Close"] < s - d["ATR"] * atr).reindex(IDX).ffill().fillna(False)
    return bull, bear


def dual(sma=200, atr=2.5):
    nb, nr = band_state("^NDX", sma, atr)
    gb, gr = band_state("^GSPC", sma, atr)
    st = pd.Series(np.nan, index=IDX)
    st[nb & gb] = 1.0
    st[nr & gr] = 0.0
    return st.ffill().fillna(0).shift(1).fillna(0).astype(bool)


def stop(inm, pct=0.08, cooldown=60):
    o = SMATrendFollowing(trailing_stop_pct=pct, trailing_stop_cooldown_days=cooldown)
    return o._apply_trailing_stop(pd.DataFrame({"in_market": inm}), price=GSPC["Close"])


def lagged_momentum(px, n=126):
    p = px.reindex(IDX).ffill()
    return (p / p.shift(n) - 1).shift(1)


# --------------------------------------------------------------------------
# Sleeves
# --------------------------------------------------------------------------
class Custom(BaseStrategy):
    def __init__(self, name, inm, lev=None):
        super().__init__(name)
        self.inm, self.lev = inm, lev

    def _add_indicator_logic(self, df):
        df = df.copy()
        df["in_market"] = self.inm.reindex(df.index).fillna(False).astype(bool)
        if self.lev is not None:
            df["target_leverage"] = self.lev.reindex(df.index).fillna(0.0)
        return df


def ndx_sleeve(inm, lev=None, leverage=3):
    """Daily returns of the TQQQ sleeve via the production engine, 1990+."""
    env = Backtester(base_ticker="^NDX", signal_ticker="^GSPC", start_date="1990-01-01",
                     period_years=40, leverage=leverage, expense_ratio=FEE,
                     initial_fund=10000, verbose=False)
    strat = Custom("x", inm, lev)
    df, _ = strat.generate_signals(get_cached_signals("^GSPC"))
    for c in ["Daily_Return_1x", "Open2Close", "Overnight_Return"]:
        df[c] = NDX[c]
    df = df.dropna(subset=["Daily_Return_1x"])
    df = df[df.index >= env.start_dt]
    res = env._run_portfolio_math(df)
    trades = int((df["in_market"] & ~df["in_market"].shift(1, fill_value=False)).sum())
    return res["equity_curve"].pct_change().fillna(0.0), trades


def lev_sleeve(px, L, gate=None):
    r = px.pct_change().reindex(IDX).fillna(0.0)
    lr = L * r - ((L - 1) * BR + (FEE if L > 1 else 0.0)) / 252
    return lr.where(gate, CASH) if gate is not None else lr


def mix(rets, weights):
    """Monthly-rebalanced fixed-weight mix of daily return series."""
    idx = rets[0].index
    R = pd.concat([x.reindex(idx) for x in rets], axis=1).fillna(0.0).to_numpy()
    w = np.asarray(weights, float)
    month = pd.Series(idx.to_period("M"))
    new_month = (month != month.shift()).to_numpy()
    hold, out = w.copy(), np.empty(len(R))
    for i in range(len(R)):
        if new_month[i] and i > 0:
            hold = w * hold.sum()
        nxt = hold * (1 + R[i])
        out[i] = nxt.sum() / hold.sum() - 1
        hold = nxt
    return pd.Series(out, index=idx)


# --------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------
def kpis(r):
    r = r.dropna()
    eq = (1 + r).cumprod()
    cagr = eq.iloc[-1] ** (252 / len(r)) - 1
    dd = (eq / eq.cummax() - 1).min()
    return dict(cagr=cagr * 100, sharpe=r.mean() / r.std() * np.sqrt(252),
                maxdd=dd * 100, calmar=cagr / abs(dd))


def rolling10(r, years=10):
    starts = pd.date_range(r.index[0], r.index[-1] - pd.DateOffset(years=years), freq="MS")
    ks = [kpis(r.loc[s:s + pd.DateOffset(years=years)]) for s in starts]
    c = np.array([k["cagr"] for k in ks])
    s = np.array([k["sharpe"] for k in ks])
    return dict(r_avg=c.mean(), r_min=c.min(), r_sh=s.mean())


def row(name, r, start="1990"):
    r = r.loc[start:]
    k = kpis(r)
    out = dict(name=name, **k, **rolling10(r))
    if start == "1990":
        out["sh_early"] = kpis(r.loc[:"2007"])["sharpe"]
        out["sh_late"] = kpis(r.loc["2008":])["sharpe"]
    yr = (1 + r).groupby(r.index.year).prod() - 1
    out["y2022"] = yr.get(2022, np.nan) * 100
    return out


def table(rows, era=True):
    head = "| Strategy | CAGR | Sharpe | MaxDD | Calmar | "
    sep = "| :--- | ---: | ---: | ---: | ---: | "
    if era:
        head += "Sharpe 90–07 | Sharpe 08–26 | "
        sep += "---: | ---: | "
    head += "10y avg CAGR | 10y worst CAGR | 10y avg Sharpe | 2022 |"
    sep += "---: | ---: | ---: | ---: |"
    lines = [head, sep]
    for x in rows:
        s = (f"| {x['name']} | {x['cagr']:.1f}% | {x['sharpe']:.2f} | {x['maxdd']:.0f}% | "
             f"{x['calmar']:.2f} | ")
        if era:
            s += f"{x['sh_early']:.2f} | {x['sh_late']:.2f} | "
        s += (f"{x['r_avg']:.1f}% | {x['r_min']:.1f}% | {x['r_sh']:.2f} | "
              f"{x['y2022']:.0f}% |")
        lines.append(s)
    return "\n".join(lines)


def main():
    VIX = GSPC["VIX"].shift(1)
    C_in = dual()
    D_in = stop(C_in)
    D, _ = ndx_sleeve(D_in)
    C, _ = ndx_sleeve(C_in)

    # 1. Signal tweaks
    sig = [row("D — production (dual + 8%/60d stop)", D), row("C — dual, no stop", C)]
    for X in (30, 35):
        sig.append(row(f"D + exit while VIX > {X}", ndx_sleeve(D_in & ~(VIX > X))[0]))
    lev = pd.Series(np.where(D_in, np.where(VIX > 30, 1.5, 3.0), 0.0), index=IDX)
    sig.append(row("D, gear down to 1.5x while VIX > 30", ndx_sleeve(D_in, lev)[0]))
    for smas in [(150, 200, 250), (100, 150, 200, 250)]:
        E = sum(dual(s).astype(float) for s in smas) / len(smas)
        stopped = stop(E > 0)
        sig.append(row(f"Lookback ensemble SMA{smas} + stop",
                       ndx_sleeve(stopped, (3 * E).where(stopped, 0.0))[0]))
    spr = load_fred("BAA10Y").reindex(IDX).ffill().shift(1)
    widening = ((spr - spr.shift(63)) > 0.5).fillna(False)
    sig.append(row("D + exit while Baa spread +50bp/63d", ndx_sleeve(D_in & ~widening)[0]))
    for p, cd in [(0.06, 60), (0.10, 60), (0.08, 20)]:
        sig.append(row(f"D, stop {p:.0%}/{cd}d (sensitivity)", ndx_sleeve(stop(C_in, p, cd))[0]))

    # 2./3. Bonds
    bonds = load_px("VUSTX")
    bond_mom_ok = (lagged_momentum(bonds) > 0).fillna(False)
    b1, b2 = lev_sleeve(bonds, 1), lev_sleeve(bonds, 2)
    b1m, b2m = lev_sleeve(bonds, 1, bond_mom_ok), lev_sleeve(bonds, 2, bond_mom_ok)
    out = D_in.reindex(IDX).fillna(False)
    Dob = D.where(out, b1)          # out-of-market -> long Treasuries
    Dobm = D.where(out, b1m)        # ... only when bond 126d momentum > 0
    div = [row("D — production", D),
           row("D, out-of-market → long Treasuries", Dob),
           row("D, out-of-market → Treasuries if 126d mom > 0", Dobm),
           row("80% [D, out→T] + 20% Treasuries 2x", mix([Dob, b2], [.8, .2])),
           row("70% [D, out→T] + 30% Treasuries 2x", mix([Dob, b2], [.7, .3])),
           row("**80% [D, out→T mom] + 20% Treasuries 2x mom** (candidate)",
               mix([Dobm, b2m], [.8, .2])),
           row("70% [D, out→T mom] + 30% Treasuries 2x mom", mix([Dobm, b2m], [.7, .3])),
           row("75% [C, out→T mom] + 25% Treasuries 2x mom",
               mix([C.where(C_in.reindex(IDX).fillna(False), b1m), b2m], [.75, .25]))]

    # Gold era (2005+)
    g2 = lev_sleeve(load_px("GC=F", "Close"), 2)
    cand = mix([Dobm, b2m], [.8, .2])
    gold = [row("D — production", D, "2005"),
            row("Candidate (80% D-out→T-mom + 20% T 2x mom)", cand, "2005"),
            row("80% [D, out→T mom] + 20% Gold 2x", mix([Dobm, g2], [.8, .2]), "2005"),
            row("70% [D, out→T mom] + 15% T 2x mom + 15% Gold 2x",
                mix([Dobm, b2m, g2], [.7, .15, .15]), "2005")]

    doc = (
        "# Sharpe-improvement screen (1990–2026)\n\n"
        "## 1. Signal tweaks (TQQQ sleeve only)\n\n" + table(sig) +
        "\n\n## 2. Bonds: out-of-market sleeve and permanent slice\n\n" + table(div) +
        "\n\n## 3. Gold era (2005–2026 only; gold futures start 2000)\n\n" +
        table(gold, era=False) +
        "\n\n> Screen only: pre-tax, monthly-rebalanced mixes, single path + 10-year "
        "monthly-stepped rolling windows (overlapping). Sharpe at rf = 0, daily, 252d.\n")
    OUTPUT_PATH.write_text(doc, encoding="utf-8")
    print(doc)


if __name__ == "__main__":
    main()
