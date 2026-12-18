# Sharpe-improvement research (Dec 2026)

[← Back to README](../README.md)

**Question:** is there a long-term strategy or indicator change that lifts the
production strategy's Sharpe ratio while keeping annual return **≥ 20%**?

**Short answer:** not from a better *timing signal*. Every signal tweak tested
lands at or below production (D). Diversification does help: hold
**momentum-gated long Treasuries instead of cash** while out of TQQQ, plus a
**20% slice of 2× Treasuries**. On 1990–2026 that lifts Sharpe **0.64 → 0.70**
(10-year rolling avg **0.72 → 0.80**), keeps CAGR at **22.2%**, and cuts the
worst drawdown **−65% → −55%**. The gain is moderate, not a step change.

Reproduce: `python backtest/sharpe_improvement_screen.py` (full tables in
[`sharpe_improvement_screen_output.md`](../backtest/sharpe_improvement_screen_output.md)).

---

## 1. Why signal tweaks can't move Sharpe much

D is a single-asset timing rule on the NASDAQ-100. Its Sharpe is capped near the
index's own in-trend Sharpe (≈0.65–0.72), whatever filter decides *when* to hold
it. This screen adds five more signal families to the earlier negative results
(EMA, vol-targeting, 3-gear leverage, options):

| Tweak | Sharpe (D = 0.64) | CAGR (D = 21.4%) | Verdict |
| :--- | ---: | ---: | :--- |
| Exit while VIX > 30 / > 35 | 0.60 / 0.64 | 19.0% / 21.1% | Worse / neutral: VIX spikes after the trend rule or the stop has already exited |
| Gear down to 1.5× while VIX > 30 | 0.62 | 20.3% | Worse |
| Multi-lookback ensemble (SMA 150/200/250, 100–250) | 0.58–0.60 | 18.0–19.2% | Worse: partial re-entries bleed in bottoming chop (same mechanism as the 3-gear result) |
| Credit-spread filter (Baa−10y widens 50 bp in 63d) | 0.64 | 21.4% | Neutral (worst 10-year window improves −3.8% → −1.0%; too little to justify a new data dependency) |

**Stop fragility (new finding).** The 8%/60d stop sits on a sharp peak. At
6%/60d Sharpe falls to 0.53. At 10%/60d or 8%/20d the worst drawdown jumps from
−65% to about −89%, because the dot-com bear slips past the stop. This doesn't
change the recommendation, but D's headline drawdown is partly fitted to one
episode, and its out-of-sample edge is probably smaller than the backtest shows.

## 2. What does help: bonds while out, plus a small bond slice

| Variant (1990–2026) | CAGR | Sharpe | MaxDD | 10y avg Sharpe | 10y worst CAGR | 2022 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| D — production (cash when out) | 21.4% | 0.64 | −65% | 0.72 | −3.8% | −34% |
| D, out → long Treasuries | 23.8% | 0.68 | −63% | 0.77 | +1.6% | **−51%** |
| D, out → Treasuries only if 126d momentum > 0 | 23.5% | 0.68 | −64% | 0.76 | +0.4% | −29% |
| **80% [D, out → T mom] + 20% Treasuries 2× (mom-gated)** | **22.2%** | **0.70** | **−55%** | **0.80** | **+2.6%** | **−23%** |
| 70% [D, out → T mom] + 30% Treasuries 2× (mom-gated) | 21.0% | 0.72 | −50% | 0.82 | +3.4% | −20% |
| 75% [C (no stop), out → T mom] + 25% Treasuries 2× mom | 23.9% | 0.71 | −68% | 0.79 | +0.4% | −35% |

*Treasuries = VUSTX (Vanguard Long-Term Treasury, total return, ≈ TLT; 2× ≈ UBT,
3× ≈ TMF). Leveraged sleeves pay (L−1) × era borrow rate + 0.95% fee. Mixes
rebalance monthly. "mom" = hold the bond sleeve only when its 126-day return
(through the prior close) is positive, else the money-market rate.*

**Why it works:** while D is in TQQQ, its daily correlation with long Treasuries
is about −0.05, so a bond slice adds return with almost no extra risk. While D is
out (≈30% of days, mostly bear markets), Treasuries have historically earned well
above cash.

**Why the momentum gate matters:** without it, 2022 is a disaster. Stocks and
bonds fell together, and the bond-while-out sleeve takes D's 2022 from −34% to
−51%. The 126-day gate sidesteps most of that (−23%) and costs almost nothing in
other years. Any bond sleeve should carry it.

**Gold (2005–2026 only, gold futures data):** swapping the 20% Treasury slice
for 20% gold 2× gives Sharpe 0.69 vs 0.63 for the Treasury candidate and 0.57
for D, with CAGR 19.3% vs 16.6% / 16.1%. A 70/15/15 mix of D (Treasuries while
out) / Treasuries 2× / gold 2× reaches Sharpe 0.70 with −38% max drawdown. This
looks promising, but it rests on only 21 years with no 1990s test. Note that
*every* variant, D included, makes under 20% CAGR on the 2005-start path (2008
and 2022 dominate it), even though its 10-year rolling average is ≈26%.

## 3. Caveats (read before acting)

- **Rate-regime tailwind.** 1990–2020 was a 30-year bond bull market. Gains are
  larger in 1990–2007 (Sharpe 0.67 → 0.73) than in 2008–2026 (0.62 → 0.68).
  With rates no longer falling secularly, expect the smaller figure going forward.
- **Screen-level evidence.** Pre-tax, frictionless mixing, lightly tuned weights
  (70/80%, 126d). A full confirm pass (rolling engine with tax, the
  defensive-rotation proxy set) has not been run.
- **Tax.** Monthly rebalancing and the momentum gate create short-term gains in
  a taxable account. Like the trailing stop, this belongs in a tax-advantaged
  account first.
- **Not stacked with A2.** The screen uses plain D, not the live D + A2 staged exit.
  The two are orthogonal (A2 changes the exit path; this changes what idle and
  sleeve capital hold), but the combination has not been tested.
- **It is incremental.** +0.06 single-path Sharpe / +0.08 rolling. The structural
  lever remains leverage: D at 2× has Sharpe 0.67 but 18% CAGR, under the 20% bar.

## 4. Recommendation

1. **Promote the out-of-market sleeve from suggestion to default**, with a
   momentum gate. The existing [defensive rotation](strategies/defensive-rotation.md)
   (best of KMLM/TLT/GLD/SHY by 126d momentum) already works this way. This
   screen gives it a clean 1990+ test on real fund data for the Treasury leg.
2. **For the tax-advantaged account, consider 80/20:** 80% production D (with
   the momentum-gated Treasury sleeve while out) + 20% 2× long Treasuries
   (momentum-gated). Expected profile: ≈22% CAGR, Sharpe ≈0.70, worst drawdown ≈−55%.
3. **Gold as a third sleeve** is the most promising follow-up, but it needs a
   pre-2000 gold series (e.g. LBMA PM fix) before it can be trusted.
