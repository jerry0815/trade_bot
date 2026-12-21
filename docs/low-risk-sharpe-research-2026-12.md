# Low-risk / high-Sharpe research (Dec 2026)

[← Back to README](../README.md)

**Question:** keep the trend *signal* that drives the production strategy, drop the
3× leverage. Which unleveraged strategy gives the **lowest drawdown at the highest
Sharpe**? This is the portfolio for money that can't take a −65% drawdown, for example
after a FIRE goal is reached. The answer is split into a **globally diversified**
version and a **US-focused** version.

**Short answer**

| | Pick | 1992–2026 CAGR / Sharpe / MaxDD | 2008+ (out-of-sample) CAGR / Sharpe / MaxDD |
| :--- | :--- | :--- | :--- |
| **Global** | **G2**: VT's own SMA200 ±2.5 ATR band, no stop; out → momentum-gated intermediate Treasuries | 8.8% / 0.82 / −17% | 6.8% / 0.62 / −17% |
| Global, max Sharpe | **G6**: 50% G2 + 50% GEM dual momentum | 9.8% / 0.91 / −21% | 7.5% / 0.67 / −21% |
| **US** | **U2**: production D signal → S&P 500 1×; out → momentum-gated intermediate Treasuries | 9.4% / 0.88 / −14% | 8.1% / 0.77 / −14% |
| Both | **X1**: 50% US (D signal → S&P, out → cash) + 50% G2 | 8.6% / 0.92 / −14% | 7.1% / 0.71 / −14% |
| *Benchmarks* | VT buy & hold · 60/40 VT/bond · S&P buy & hold | 7.8% / 0.51 / −57% · 6.2% / 0.62 / −38% · 10.1% / 0.62 / −56% | 6.9% / 0.43 / −54% · 5.0% / 0.47 / −37% · 10.4% / 0.60 / −52% |

The trend filter keeps buy-and-hold-like returns while cutting the worst drawdown to
about a third. It doesn't beat a US bull market: S&P buy & hold returned 10.4% after
2008, versus 8.1% for U2.

Reproduce: `python backtest/low_risk_screen.py` (full tables in
[`low_risk_screen_output.md`](../backtest/low_risk_screen_output.md)).

---

## 0. Conventions

- **Execution:** close-to-close daily returns. A signal decided at close *t* is held
  from *t+1*. Production D's execution-day `in_market` column is lagged one more day.
  This is a screen; the next-day-open engine is used only for the 3× D sleeve.
- **Taxes (non-US investor, conservative):**
  - 30% withholding on US dividends, bond coupons and money-market interest.
  - UCITS (Irish-domiciled) ETFs cut withholding to about 15% and avoid US estate tax.
  - Capital-gains and Taiwan AMT taxes are **not** in these tables. §4 covers them.
- **Cash** = 0.8 × era borrow rate × (1 − 30%).
- **Bonds (gated):** intermediate Treasuries (VFITX), held only while their 126-day
  momentum is above 0; otherwise cash. The gate is what kept 2022 at −3% to −5% instead of
  a bond crash on top of a stock decline.
- **VT before 2008-06** is the repo's MSCI World + EM splice (`generate_vt_table.py`).
  The band's ATR is the 14-day mean |close change|, because the early proxy has no
  reliable intraday range. **2008+ is the honest test:** it uses the real VT and was
  never used for tuning.
- **Turnover:**

  | Signal | Entries per year | Time in market |
  | :--- | ---: | ---: |
  | D signal | 0.73 | 68% |
  | VT band | 0.92 | 70% |
  | GEM | 1.4 switches per year | — |

---

## 1. Global (diversified)

| Strategy | CAGR | Sharpe | MaxDD | 2008 | 2022 | Worst 10y CAGR | 2008+ CAGR / Sharpe / MaxDD |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| VT buy & hold | 7.8% | 0.51 | −57% | −39% | −19% | −2.0% | 6.9% / 0.43 / −54% |
| 60/40 VT / total bond | 6.2% | 0.62 | −38% | −24% | −17% | 0.8% | 5.0% / 0.47 / −37% |
| G1 VT own band → cash | 7.4% | 0.73 | −19% | −5% | −3% | 2.4% | 5.8% / 0.55 / −19% |
| **G2 VT own band → bonds (gated)** | **8.8%** | **0.82** | **−17%** | +3% | −3% | 4.0% | **6.8% / 0.62 / −17%** |
| G3 VT 10-month SMA → cash | 7.2% | 0.67 | −27% | −7% | −7% | 1.6% | 5.0% / 0.45 / −27% |
| G4 D signal → VT, out → bonds (gated) | 7.7% | 0.75 | −16% | +5% | −3% | 4.0% | 5.5% / 0.52 / −16% |
| G5 GEM (US / intl / bonds, monthly) | 10.6% | 0.76 | −34% | −7% | −17% | 5.3% | 7.9% / 0.57 / −34% |
| **G6 50% G2 + 50% GEM** | **9.8%** | **0.91** | −21% | −2% | −10% | 4.8% | **7.5% / 0.67 / −21%** |

**Reading**

- **G2 is the global pick.** Its own trend, measured on VT itself, keeps VT's return
  after 2008 (6.8% vs 6.9%) with a third of the drawdown (−17% vs −54%). Gated bonds,
  rather than cash, add about 1.4pp a year and turned 2000–02 positive.
- **Use VT's own signal, not D's (G4).** D reads US indices, which drifted out of step
  with global equities after 2008 (2008+ Sharpe 0.52 vs 0.62).
- **G6 has the best global Sharpe.** GEM is a different mechanism: 12-month relative
  momentum, monthly. Pairing it with a 200-day band diversifies *signal* risk. The cost
  is a larger 2022 (−10%), because GEM held stocks into that year.

**Rejected on VT** (see `Rejected variants` in the output)

| Variant | Full-period Sharpe | 2008+ CAGR / Sharpe | Verdict |
| :--- | ---: | :--- | :--- |
| VT band + 8% VT trailing stop → bonds | 0.79 | 4.4% / 0.45 | Best pre-2008 (Sharpe 1.29), worst after |
| VT band + 6% VT stop → cash | 0.42 | 0.7% / 0.12 | Whipsawed by ordinary corrections |
| Dual VT & S&P band | 0.71 | 5.3% / 0.48 | Slower, no better |

A stop protects a 3× sleeve because each 8% index pullback costs about 24%. On 1× VT
the stop just sells normal corrections and locks you out for 60 days. **Don't port the
stop or the dual rule to an unleveraged global fund.**

---

## 2. US-focused

| Strategy | CAGR | Sharpe | MaxDD | 2008 | 2022 | Worst 10y CAGR | 2008+ CAGR / Sharpe / MaxDD |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| S&P 500 buy & hold | 10.1% | 0.62 | −56% | −37% | −19% | −3.9% | 10.4% / 0.60 / −52% |
| 60/40 S&P / total bond | 7.5% | 0.73 | −36% | −23% | −17% | −0.4% | 7.0% / 0.64 / −35% |
| U1 D signal → S&P 1×, out → cash | 8.3% | 0.80 | −14% | −4% | −5% | 3.6% | 7.3% / 0.72 / −14% |
| **U2 D signal → S&P 1×, out → bonds (gated)** | **9.4%** | **0.88** | **−14%** | +4% | −5% | **5.6%** | **8.1% / 0.77 / −14%** |
| U3 S&P own band (no stop) → cash | 8.6% | 0.76 | −22% | 0% | −17% | 3.2% | 8.1% / 0.72 / −22% |
| U4 D signal → S&P vol-target 12% → cash | 7.2% | 0.80 | **−12%** | −2% | −3% | 3.3% | 6.4% / 0.72 / −12% |
| U5 D signal → NDX 1×, out → cash | 12.5% | 0.79 | −24% | −6% | −9% | 2.5% | 9.2% / 0.71 / −20% |
| U6 ⅓ production D (3×) + ⅔ bonds (gated) | 11.7% | 0.75 | −28% | −1% | −9% | 2.7% | 9.1% / 0.72 / −20% |
| *D signal → S&P 2× (rejected)* | 11.9% | 0.64 | −28% | −8% | −13% | 2.9% | 11.2% / 0.61 / −28% |

**Reading**

- **U2 is the US pick, and it wins on every column.** It has the highest Sharpe in the
  whole screen, the best worst-10-year (+5.6%), the shallowest drawdown short of vol
  targeting, and it holds up out-of-sample (2008+ Sharpe 0.77).
- **Unlike on VT, D's stop helps here.** The S&P's own band without the stop (U3) lets
  2022 run to −17%; D's 8% GSPC stop got out early.
- **U4 is the absolute-lowest-risk option** (−12%, vol 9%). It gives up about 2pp a year
  versus U2 for 2pp less drawdown. That's only worth it if −14% is still too much.
- **U5 and U6 are for more growth** (about 12%) at a −24% to −28% drawdown. U6 reuses
  the production 3× sleeve directly.
- **2× (rejected):** the extra return comes with a disproportionate drawdown, so Sharpe
  falls to 0.64.

---

## 3. Mixing the two

X1 = 50% U1 + 50% G2 has the highest full-period Sharpe in the screen: **0.92**, MaxDD
**−13.6%**, worst year −7%. The two halves use different signals on different markets,
so a failure of one signal (for example, the US stop whipsawing) hits only half the money.
Swapping U1 for U2 in X1 is a reasonable live variant; it wasn't screened separately.

---

## 4. In a FIRE plan (daily simulation with Taiwan AMT)

These results come from the FIRE study in
[`docs/fire-handoff/FIRE_research_handoff.md`](fire-handoff/FIRE_research_handoff.md).
That study used a separate daily simulator with guardrails, a 3-year cash tent, Taiwan
AMT (20% on overseas income above an inflation-indexed NT$7.5M once it reaches NT$1M) and
cost-basis tracking. Setup: start at NT$30M, spend NT$0.5M or NT$1M a year, inflation
adjusted, over 20 years, with 204 monthly starts from 1990 to 2006.

| Strategy | Spend / yr | P(ever below NT$20M real) | Worst DD | 20-yr real median | Median cumulative tax |
| :--- | :--- | ---: | ---: | ---: | ---: |
| VT buy & hold | 0.5M | 54% | −60% | 53.6M | 0 |
| 60/40 | 0.5M | 26% | −41% | 41.7M | 0 |
| U1 (D signal → S&P) | 0.5M | **0%** | −17% | 67.1M | 2.8M |
| G2 (VT band → bonds) | 0.5M | **0%** | −20% | 74.5M | 3.9M |
| VT buy & hold | 1.0M | 81% | −61% | 37.1M | 0 |
| U1 | 1.0M | **0%** | −21% | 48.9M | 1.1M |
| G2 | 1.0M | **0%** | −23% | 56.9M | 2.4M |

The trend versions pay capital-gains tax on each exit. The annual December
gain-harvest, which uses the NT$7.5M AMT exemption, keeps that small relative to the
drawdown protection. Most of the 1990–2006 starts fall in the period where the VT
splice looks strongest, so G2's row is optimistic.

---

## 5. Caveats

1. **Few bear markets.** The drawdown cut comes mostly from sidestepping 2000–02 and
   2008. Plan for about −25% to −30%, not the −14% to −17% backtest figure.
2. **Gap risk.** A trend filter can't dodge a one-day crash. In 1987 the D stop happened
   to exit beforehand, which is luck as much as design.
3. **Lags in V-shaped recoveries.** The strategies are out of the market 30% of the time
   and re-enter late, as in 2009 and 2020. Expect to trail buy and hold in strong bull
   runs. Since 2008, U2 has trailed the S&P by 2.3pp a year.
4. **Pre-2008 VT is a splice,** and GEM uses mutual-fund proxies. The global
   full-period numbers are rosier than 2008+.
5. **The D signal parameters were tuned on 1990–2026 NDX.** U-strategies inherit that
   selection bias. The 2008+ columns are the better guide.

---

## 6. Live implementation notes (not wired into the bot)

| Leg | Holding (UCITS where possible) | Signal |
| :--- | :--- | :--- |
| G2 | VWRA (or VT) | VT close vs SMA200 ± 2.5 × 14-day mean \|Δclose\|, hysteresis, no stop |
| U2 | CSPX (or VOO) | Production D `in_market` (same as the daily report) |
| Out of market | 7–10y Treasury UCITS (e.g. IBTM); short T-bill ETF (e.g. IB01) when bond 126-day momentum ≤ 0 | — |

All legs trade less than once a year.
