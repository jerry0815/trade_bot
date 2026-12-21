"""Low-risk / high-Sharpe screen: borrow the trend signal, drop the leverage.

Question: for capital that must not suffer a deep drawdown (e.g. after a FIRE
goal is reached), which trend-filtered, UNLEVERAGED strategy gives the lowest
risk at the highest Sharpe? Two families:

  Global (diversified)  -- VT and friends; signals computed on VT itself.
  US-focused            -- S&P 500 / Nasdaq-100; signals from the production
                           dual-signal D (NDX & GSPC SMA200 +/- 2.5 ATR + 8%/60d
                           GSPC stop) or the S&P's own band.

Conventions (screen, not the production engine):
  * close-to-close daily returns; a signal decided at close t is held from t+1
    (production D's execution-day in_market column, lagged one more day);
  * non-US investor, conservative: 30% withholding on US dividends, bond coupons
    and money-market interest (UCITS ETFs would cut this to ~15%);
  * out-of-market cash = 0.8 x era borrow rate x (1 - 30%);
  * "bonds (gated)" = intermediate Treasuries (VFITX) only while their 126-day
    momentum is > 0, else cash -- this is what kept 2022 small;
  * VT before 2008-06 is the repo's MSCI World + EM splice (generate_vt_table);
    its ATR uses the 14-day mean |close change| because the early proxy has no
    reliable intraday range. 2008+ (real VT, never used for tuning) is the
    honest out-of-sample check.

Data: VFINX (S&P 500 fund, TR), VFITX (intermediate Treasury fund, TR, 1991-10+,
back-filled with VBMFX), VBMFX (total bond, TR), PRITX / VGTSX (international
stock funds, for GEM), ^FVX (5y yield, coupon-withholding proxy). Pre-tax at
the investor level (no capital-gains / Taiwan AMT; see docs for that).

Run:
    python backtest/low_risk_screen.py
"""
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
from backtest.strat_backtest import DATA_CACHE, get_cached_data, get_cached_signals  # noqa: E402
from backtest.combined_system_comparison import make_configs  # noqa: E402
from backtest.generate_vt_table import SPLICE_KEY, build_spliced_vt  # noqa: E402

warnings.filterwarnings("ignore")
OUTPUT_PATH = REPO_ROOT / "backtest" / "low_risk_screen_output.md"
WHT = 0.30
START, OOS = "1992-01-01", "2008-01-01"

GSPC = get_cached_signals("^GSPC")
NDX = get_cached_signals("^NDX")
IDX = GSPC.index[GSPC.index >= "1990-01-01"]
BR = GSPC["BR"].reindex(IDX).ffill()
CASH = BR * 0.8 * (1 - WHT) / 252


def px(ticker):
    s = pd.to_numeric(get_cached_data(ticker)["Adj Close"], errors="coerce").dropna()
    return s.reindex(IDX.union(s.index)).ffill().reindex(IDX)


def ret(p):
    return p.pct_change().fillna(0.0)


def lag(sig):
    return sig.astype(float).shift(1).fillna(0).astype(bool)


def hysteresis(buy, sell):
    st = pd.Series(np.nan, index=buy.index)
    st[buy] = 1.0
    st[sell] = 0.0
    return st.ffill().fillna(0).astype(bool)


def atr_band(p, k=2.5, n=200, atr_n=14):
    sma, atr = p.rolling(n).mean(), p.diff().abs().rolling(atr_n).mean()
    return hysteresis(p > sma + k * atr, p < sma - k * atr)


def mix(rets, weights):
    """Fixed weights, rebalanced at each month end."""
    R = pd.concat(rets, axis=1).fillna(0.0).values
    w = np.asarray(weights, float)
    month_end = pd.Series(IDX, index=IDX).groupby(IDX.to_period("M")).transform("max").values == IDX.values
    out, h = np.zeros(len(R)), w.copy()
    for i in range(len(R)):
        nh = h * (1 + R[i])
        out[i] = nh.sum() / h.sum() - 1
        h = w * nh.sum() if month_end[i] else nh
    return pd.Series(out, index=IDX)


# ---------------------------------------------------------------- sleeves
SPX = ret(px("VFINX")) - 0.013 * WHT / 252
NDX1 = ret(NDX["Close"].reindex(IDX).ffill()) - 0.002 / 252          # price only (conservative)
AGG = ret(px("VBMFX")) - 0.04 * WHT / 252
ITB = (ret(px("VFITX")) - px("^FVX") / 100 * WHT / 252).where(IDX >= "1991-11-01", AGG)
ITBg = ITB.where(lag((1 + ITB).cumprod().pct_change(126) > 0), CASH)
INTL = ret(px("PRITX"))

build_spliced_vt()
vt_px = pd.to_numeric(DATA_CACHE[SPLICE_KEY]["Close"], errors="coerce")
vt_px = vt_px.reindex(IDX.union(vt_px.index)).ffill().reindex(IDX)
VT = ret(vt_px) + (0.020 * (1 - WHT) - 0.0007) / 252                 # price splice + net dividends

# production D signal (dual NDX/GSPC band + 8%/60d GSPC stop)
cfg = {k: s for k, _, s, *_ in make_configs()}
d_df, _ = cfg["D"].generate_signals(get_cached_signals("^GSPC"))
posD = lag(d_df["in_market"].reindex(IDX).fillna(False).astype(bool))
posVT = lag(atr_band(vt_px))
posSPX = lag(atr_band(GSPC["Close"].reindex(IDX).ffill()))
vt_me = vt_px.resample("ME").last()
posFaber = lag((vt_me > vt_me.rolling(10).mean()).reindex(IDX, method="ffill").fillna(False))


def vol_target(x, target=0.12, n=20):
    w = (target / (x.rolling(n).std() * np.sqrt(252))).clip(upper=1.0).shift(1).fillna(0)
    return w * x + (1 - w) * CASH


def gem():
    """Antonacci GEM, monthly, decided on the prior close: US (VFINX) vs intl
    (PRITX) when US 12m return beats T-bills, else total bond (VBMFX)."""
    us_p, in_p, cash_p = (1 + SPX).cumprod(), (1 + INTL).cumprod(), (1 + CASH).cumprod()
    m = lambda s: s / s.shift(252) - 1
    us, intl, tb = m(us_p), m(in_p), m(cash_p)
    choice = pd.Series(np.where(us > tb, np.where(us >= intl, 0, 1), 2), index=IDX)
    month_end = pd.Series(IDX, index=IDX).groupby(IDX.to_period("M")).transform("max") == IDX
    held = choice.where(month_end).ffill().shift(1).fillna(2).astype(int)
    legs = np.column_stack([SPX.values, INTL.values, AGG.values])
    return pd.Series(legs[np.arange(len(IDX)), held.values], index=IDX), held


GEM, gem_held = gem()


def trailing_stop(state, price, pct, cool=60):
    """Exit when close < (1-pct) x peak close since entry; then stay out `cool` days."""
    a, p = state.values, price.values
    out, peak, cd = np.zeros(len(a), bool), None, 0
    for i in range(len(a)):
        if cd > 0:
            cd -= 1; peak = None; continue
        if not a[i]:
            peak = None; continue
        peak = p[i] if peak is None else max(peak, p[i])
        if p[i] < peak * (1 - pct):
            cd, peak = cool, None; continue
        out[i] = True
    return pd.Series(out, index=state.index)


vt_state = atr_band(vt_px)
gspc_px = GSPC["Close"].reindex(IDX).ffill()
REJECTED = {
    "VT own band + 6% VT stop → cash": VT.where(lag(trailing_stop(vt_state, vt_px, 0.06)), CASH),
    "VT own band + 8% VT stop → cash": VT.where(lag(trailing_stop(vt_state, vt_px, 0.08)), CASH),
    "VT own band + 8% VT stop → bonds (gated)": VT.where(lag(trailing_stop(vt_state, vt_px, 0.08)), ITBg),
    "Dual VT & S&P band → cash": VT.where(lag(hysteresis(
        (vt_px > vt_px.rolling(200).mean() + 2.5 * vt_px.diff().abs().rolling(14).mean())
        & (gspc_px > gspc_px.rolling(200).mean() + 2.5 * gspc_px.diff().abs().rolling(14).mean()),
        (vt_px < vt_px.rolling(200).mean() - 2.5 * vt_px.diff().abs().rolling(14).mean())
        & (gspc_px < gspc_px.rolling(200).mean() - 2.5 * gspc_px.diff().abs().rolling(14).mean()))), CASH),
    "D signal → VT, out → cash": None,   # filled below
    "D signal → S&P 2x, out → cash": None,
}

GLOBAL = {
    "VT buy & hold": VT,
    "60/40 VT / total bond": mix([VT, AGG], [0.6, 0.4]),
    "G1 VT own band (SMA200 ±2.5 ATR) → cash": VT.where(posVT, CASH),
    "**G2 VT own band → bonds (gated)**": VT.where(posVT, ITBg),
    "G3 VT 10-month SMA (monthly) → cash": VT.where(posFaber, CASH),
    "G4 D signal → VT, out → bonds (gated)": VT.where(posD, ITBg),
    "G5 GEM dual momentum (US / intl / bonds)": GEM,
    "**G6 50% G2 + 50% GEM**": mix([VT.where(posVT, ITBg), GEM], [0.5, 0.5]),
}
US = {
    "S&P 500 buy & hold": SPX,
    "60/40 S&P / total bond": mix([SPX, AGG], [0.6, 0.4]),
    "**U1 D signal → S&P 1x, out → cash**": SPX.where(posD, CASH),
    "U2 D signal → S&P 1x, out → bonds (gated)": SPX.where(posD, ITBg),
    "U3 S&P own band (single signal, no stop) → cash": SPX.where(posSPX, CASH),
    "U4 D signal → S&P vol-target 12% → cash": vol_target(SPX).where(posD, CASH),
    "U5 D signal → NDX 1x, out → cash": NDX1.where(posD, CASH),
    "U6 ⅓ D (3x prod.) + ⅔ bonds (gated)": None,                      # filled below
}
CROSS = {"**X1 50% U1 (US) + 50% G2 (global)**": mix([SPX.where(posD, CASH), VT.where(posVT, ITBg)], [0.5, 0.5])}

# U6 needs the production 3x D sleeve (next-day-open engine)
from backtest.strat_backtest import Backtester  # noqa: E402
d_eng = d_df.copy()
for c in ["Daily_Return_1x", "Open2Close", "Overnight_Return"]:
    d_eng[c] = NDX[c]
d_eng = d_eng.dropna(subset=["Daily_Return_1x"])
d_eng = d_eng[d_eng.index >= "1990-01-01"]
D3 = Backtester(leverage=3, expense_ratio=0.0095, verbose=False)._run_portfolio_math(d_eng)["equity_curve"].pct_change().fillna(0).reindex(IDX).fillna(0)
US["U6 ⅓ D (3x prod.) + ⅔ bonds (gated)"] = mix([D3, ITBg], [1 / 3, 2 / 3])
REF = {"D (production 3x, reference)": D3}
REJECTED["D signal → VT, out → cash"] = VT.where(posD, CASH)
REJECTED["D signal → S&P 2x, out → cash"] = (2 * SPX - (BR + 0.009) / 252).where(posD, CASH)


def metrics(x, a, b="2026-12-31"):
    x = x.loc[a:b]
    c = CASH.loc[x.index]
    eq = (1 + x).cumprod()
    cagr = eq.iloc[-1] ** (252 / len(x)) - 1
    dd = eq / eq.cummax() - 1
    yr = (1 + x).groupby(x.index.year).prod() - 1
    starts = pd.date_range(x.index[0], x.index[-1] - pd.DateOffset(years=10), freq="MS")
    r10 = [(1 + x.loc[s:s + pd.DateOffset(years=10)]).prod() ** 0.1 - 1 for s in starts]
    ex = x - c
    return {
        "CAGR %": cagr * 100, "Vol %": x.std() * np.sqrt(252) * 100,
        "Sharpe": x.mean() / x.std() * np.sqrt(252),
        "Excess Sharpe": ex.mean() / ex.std() * np.sqrt(252),
        "MaxDD %": dd.min() * 100, "Ulcer": np.sqrt((dd ** 2).mean()) * 100,
        "Worst yr %": yr.min() * 100,
        "2000-02 %": ((1 + x.loc["2000":"2002"]).prod() - 1) * 100 if a < "2000" else np.nan,
        "2008 %": yr.get(2008, np.nan) * 100, "2022 %": yr.get(2022, np.nan) * 100,
        "Worst 10y CAGR %": min(r10) * 100,
    }


def entries_per_year(pos):
    return (pos & ~pos.shift(1, fill_value=False)).sum() / (len(pos) / 252)


def table(group):
    rows = []
    for name, x in group.items():
        full, oos = metrics(x, START), metrics(x, OOS)
        rows.append({"Strategy": name, **{k: full[k] for k in ["CAGR %", "Vol %", "Sharpe", "Excess Sharpe", "MaxDD %",
                                                                   "Ulcer", "Worst yr %", "2000-02 %", "2008 %", "2022 %", "Worst 10y CAGR %"]},
                     "2008+ CAGR %": oos["CAGR %"], "2008+ Sharpe": oos["Sharpe"], "2008+ MaxDD %": oos["MaxDD %"]})
    df = pd.DataFrame(rows).set_index("Strategy")
    head = "| Strategy | " + " | ".join(df.columns) + " |"
    sep = "| :--- | " + " | ".join("---:" for _ in df.columns) + " |"
    body = ["| " + n + " | " + " | ".join("—" if pd.isna(v) else f"{v:.2f}" for v in r) + " |" for n, r in df.iterrows()]
    return "\n".join([head, sep, *body])


if __name__ == "__main__":
    out = [f"# Low-risk / high-Sharpe screen (generated by backtest/low_risk_screen.py)", "",
           f"Full period {START[:4]}–2026; '2008+' = out-of-sample (real VT, post-tuning). "
           "Close-to-close, signals lagged one day, 30% withholding on US income, pre-capital-gains-tax.", ""]
    for title, g in [("Global (diversified)", GLOBAL), ("US-focused", US), ("Cross (half US, half global)", CROSS), ("Rejected variants", REJECTED), ("Reference", REF)]:
        out += [f"## {title}", "", table(g), ""]
    out += ["## Turnover (entries per year)", "",
            f"- D signal: {entries_per_year(posD):.2f}  (in market {posD.mean():.0%} of days)",
            f"- VT own band: {entries_per_year(posVT):.2f}  (in market {posVT.mean():.0%})",
            f"- S&P own band: {entries_per_year(posSPX):.2f}  (in market {posSPX.mean():.0%})",
            f"- VT 10-month SMA: {entries_per_year(posFaber):.2f}",
            f"- GEM switches: {(gem_held != gem_held.shift()).sum() / (len(IDX) / 252):.2f} per year", ""]
    text = "\n".join(out)
    print(text)
    OUTPUT_PATH.write_text(text)
