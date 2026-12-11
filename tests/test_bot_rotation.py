"""Per-account defensive holding in the live report (network-free): the
tax-advantaged account follows the rotation (or SGOV under the cash floor),
the taxable account always holds SGOV. Reuses test_bot_a2's synthetic
download, with distinct adjusted prices for the defensive assets and SGOV."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bot
from test_bot_a2 import CRASH, UPTREND, _report, _st

OUT = UPTREND + [CRASH] * 6          # both accounts hold 1/3 TQQQ (A2 day 5)
N = len(OUT)


def _growth(total):
    """Adjusted price compounding to `total` over the whole history (constant
    daily rate, so every 126-day momentum is the same number)."""
    return 100 * (1 + total) ** (np.arange(N) / (N - 1))


def _126(total):
    return (1 + total) ** (126 / (N - 1)) - 1


# SGOV pays its return as distributions: flat Close, rising Adj Close.
SGOV = (np.full(N, 100.0), _growth(0.05))
GLD_WINS = {"KMLM": _growth(0.02), "TLT": _growth(-0.05), "GLD": _growth(0.30),
            "SHY": _growth(0.04), "SGOV": SGOV}
NOTHING_BEATS_CASH = {"KMLM": _growth(-0.10), "TLT": _growth(-0.05), "GLD": _growth(0.01),
                      "SHY": _growth(0.03), "SGOV": SGOV}


def _split(msg):
    alloc = msg.split("ASSET ALLOCATION")[1].split("TRAILING STOP")[0]
    tax_adv, taxable = msg.split("RECOMMENDED ACTION")[1].split("• Taxable account")
    return alloc, tax_adv, taxable


def test_401k_holds_rotation_winner_taxable_holds_sgov(monkeypatch):
    alloc, tax_adv, taxable = _split(_report(monkeypatch, OUT, GLD_WINS))
    assert "1/3 TQQQ, rest in GLD" in tax_adv
    assert "Defensive holding: GLD — rotation winner" in tax_adv
    assert "1/3 TQQQ, rest in SGOV" in taxable
    assert "Defensive holding: SGOV always — no rotation in a taxable account" in taxable
    assert "GLD is taxed as a collectible" in taxable
    assert "Tax-advantaged holds: **GLD — rotation winner" in alloc
    assert "Taxable account holds: **SGOV always" in alloc


def test_allocation_shows_adjusted_momentums_and_cash_floor(monkeypatch):
    alloc, _, _ = _split(_report(monkeypatch, OUT, GLD_WINS))
    assert "126-day total return, adjusted" in alloc
    assert f"GLD:  {_126(0.30)*100:+.2f}%" in alloc
    assert f"TLT:  {_126(-0.05)*100:+.2f}%" in alloc
    # SGOV's momentum comes from Adj Close (its Close is flat: +0.00%).
    assert f"SGOV: {_126(0.05)*100:+.2f}% (cash floor)" in alloc
    assert "+0.00%" not in alloc
    assert "SHY / SGOV" not in alloc
    assert bot.rotation_policy_text() in alloc


def test_floor_case_holds_sgov_in_both_accounts(monkeypatch):
    alloc, tax_adv, taxable = _split(_report(monkeypatch, OUT, NOTHING_BEATS_CASH))
    assert "Tax-advantaged holds: **SGOV — nothing beat cash**" in alloc
    assert "rest in SGOV" in tax_adv and "Defensive holding: SGOV — nothing beat cash" in tax_adv
    assert "rest in SGOV" in taxable


def test_missing_asset_is_shown_as_no_data_not_zero(monkeypatch):
    nan = np.full(N, np.nan)
    defensive = dict(GLD_WINS, TLT=None, KMLM=nan)   # TLT not downloaded, KMLM empty
    alloc, tax_adv, _ = _split(_report(monkeypatch, OUT, defensive))
    assert "TLT:  n/a (no data)" in alloc and "KMLM: n/a (no data)" in alloc
    assert "rest in GLD" in tax_adv


def test_missing_sgov_drops_the_floor(monkeypatch):
    alloc, tax_adv, taxable = _split(_report(monkeypatch, OUT, dict(NOTHING_BEATS_CASH, SGOV=None)))
    assert "SGOV: n/a (no data) (cash floor not applied)" in alloc
    assert "rest in SHY" in tax_adv          # best asset wins without a floor
    assert "rest in SGOV" in taxable


def test_fully_invested_has_no_defensive_line_under_actions(monkeypatch):
    msg = _report(monkeypatch, UPTREND, {t: (v[0][:len(UPTREND)], v[1][:len(UPTREND)])
                                         if isinstance(v, tuple) else v[:len(UPTREND)]
                                         for t, v in GLD_WINS.items()})
    alloc, tax_adv, taxable = _split(msg)
    assert "Defensive holding:" not in tax_adv + taxable
    assert "Tax-advantaged holds: **GLD" in alloc


def test_report_downloads_sgov_and_passes_the_policy(monkeypatch):
    seen = {}
    real = bot.get_current_defensive_rotation

    def spy(data, **kw):
        seen.update(kw)
        return real(data, **kw)

    monkeypatch.setattr(bot, "get_current_defensive_rotation", spy)
    monkeypatch.setattr(bot, "ROTATION_POLICY", dict(abs_threshold=False, rebalance="daily",
                                                     hysteresis=0.0))
    alloc, tax_adv, _ = _split(_report(monkeypatch, OUT, NOTHING_BEATS_CASH))
    assert seen == bot.ROTATION_POLICY
    assert "rest in SHY" in tax_adv and "no cash floor" in alloc
    tickers = []
    monkeypatch.setattr(bot, "_download_with_retry",
                        lambda t, *a, **k: tickers.append(t) or (_ for _ in ()).throw(StopIteration))
    with pytest.raises(StopIteration):
        bot.generate_market_report(None, None, None)
    assert tickers[0].split() == ["QQQ", "TQQQ", "SPY", "^VIX", "KMLM", "TLT", "GLD", "SHY", "SGOV"]


@pytest.mark.parametrize("rot, note", [
    ({"momentums": {"GLD": 0.1, "TLT": 0.0}, "cash_momentum": 0.02, "winner": "GLD"},
     "GLD — rotation winner (best 126d total return, beats SGOV)"),
    ({"momentums": {"GLD": 0.01}, "cash_momentum": 0.02, "winner": "SGOV"},
     "SGOV — nothing beat cash"),
    ({"momentums": {}, "cash_momentum": 0.02, "winner": "SGOV"},
     "SGOV — no defensive asset data"),
])
def test_rotation_holding_note(rot, note):
    assert bot.rotation_holding_note(dict(rot, excluded=[])) == note


def test_holding_note_when_turnover_rule_keeps_the_old_pick(monkeypatch):
    monkeypatch.setattr(bot, "ROTATION_POLICY", dict(abs_threshold=True, rebalance="daily",
                                                     hysteresis=0.02))
    kept = {"momentums": {"GLD": 0.03, "TLT": 0.01}, "cash_momentum": 0.02,
            "winner": "SGOV", "excluded": []}
    assert bot.rotation_holding_note(kept) == (
        "SGOV — kept until the switching rule is met (daily re-pick, switch only on a 2pp lead; "
        "top today: GLD)")
    kept = dict(kept, winner="TLT")
    assert bot.rotation_holding_note(kept).startswith("TLT — rotation holding, kept until")


def test_format_account_action_note_only_when_out():
    out = bot.format_account_action("Taxable", _st("exit", 1, 1 / 3, 0), "TQQQ", "SGOV", "why")
    assert "rest in SGOV (today: 100%) | Base signal: SELL/CASH\n  Defensive holding: why\n" in out
    full = bot.format_account_action("Taxable", _st("full", 1, 1, base="BUY/HOLD"), "TQQQ",
                                     "SGOV", "why")
    assert "Defensive holding" not in full
