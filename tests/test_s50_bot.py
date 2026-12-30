"""Unit tests for SMA50ThreeStateVol (31%/29% vol hysteresis) and the dedicated
S50 Discord channel integration in bot.py. Fully network-free."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bot
import backtest.strat_backtest as sb
from backtest.strat_backtest import SMA50ThreeStateVol

REPORT_TICKERS = ("QQQ", "TQQQ", "SPY", "^VIX", "KMLM", "TLT", "GLD", "SHY")


def _bars(closes, idx, spread=0.5):
    c = np.asarray(closes, dtype=float)
    return pd.DataFrame(
        {"Open": c, "High": c + spread, "Low": c - spread, "Close": c,
         "Adj Close": c, "Volume": 1.0},
        index=idx,
    )


def _mock_market_data(qqq_closes, gld_boost=False, spread=0.5):
    idx = pd.bdate_range("2025-01-01", periods=len(qqq_closes), name="Date")
    vix = _bars([15.0] * len(qqq_closes), idx, spread=0.1)
    flat = _bars([100.0] * len(qqq_closes), idx, spread=0.1)
    frames = {}
    for t in REPORT_TICKERS:
        if t == "^VIX":
            frames[t] = vix
        elif t in ("QQQ", "TQQQ", "SPY"):
            frames[t] = _bars(qqq_closes, idx, spread=spread)
        elif t == "GLD" and gld_boost:
            frames[t] = _bars(100.0 + np.arange(len(qqq_closes)) * 0.5, idx, spread=0.1)
        else:
            frames[t] = flat
    df = pd.concat(frames, axis=1).swaplevel(axis=1)
    df.columns.names = ["Price", "Ticker"]
    return df


def _s50():
    return SMA50ThreeStateVol(
        sma_window=50, atr_multiplier=1.0, vol_window=20,
        vol_exit=0.31, vol_reenter=0.29,
    )


def test_calm_uptrend_holds_bull_3x():
    closes = list(100.0 + np.arange(160) * 0.25)
    data = _mock_market_data(closes)
    st = _s50().get_live_stats("QQQ", "TQQQ", data=data)

    assert st["s50_state_today"] == "BULL_3X"
    assert st["s50_state_next"] == "BULL_3X"
    assert not st["signal_changed"]
    assert st["target_leverage_next"] == pytest.approx(3.0)
    assert not st["vol_panic_next"]
    assert st["band_position"] == "ABOVE_UPPER"


def test_calm_pullback_below_lower_band_downgrades_to_weak_1x():
    # Smooth uptrend followed by a gentle steady drift below SMA50 - 1*ATR14
    # while keeping 20d realized vol well under 31%.
    up = list(100.0 + np.arange(120) * 0.25)  # reaches 129.75
    # Gentle decline: -0.35/day for 25 days -> ~-0.28%/day -> vol ~5% << 31%
    down = [up[-1] - 0.35 * (k + 1) for k in range(25)]
    data = _mock_market_data(up + down, spread=0.2)

    strat = _s50()
    # Find the exact day where s50_state first switches BULL_3X -> WEAK_1X
    strat.get_live_stats("QQQ", "TQQQ", data=data)
    states = strat.df["s50_state"]
    flip_pos = int(np.where((states.shift(1) == "BULL_3X") & (states == "WEAK_1X"))[0][0])

    # Truncate so that flip_pos - 1 is "today" (signal fires at today's close for tomorrow's open)
    sub_data = data.iloc[:flip_pos]
    st = _s50().get_live_stats("QQQ", "TQQQ", data=sub_data)
    assert st["s50_state_today"] == "BULL_3X"
    assert st["s50_state_next"] == "WEAK_1X"
    assert st["signal_changed"]
    assert st["target_leverage_next"] == pytest.approx(1.0)

    msg = bot.generate_s50_report(_s50(), shared_data=sub_data)
    assert "Signal Change Detected" in msg
    assert "Downgrade — SELL TQQQ, BUY 100% QQQ (1x) at next open" in msg
    assert len(msg) < bot.DISCORD_MAX_LEN


def test_vol_panic_hysteresis_31_exit_and_29_reenter():
    # Build calm uptrend, then alternating +/-2.3% moves (annualized vol ~36% > 31%)
    # to trigger panic, then shrink amplitude to ~1.9% (vol ~30%, stays in panic due
    # to 29% hysteresis), then flat (vol -> 0% <= 29%, exits panic).
    calm = list(100.0 + np.arange(140) * 0.2)
    cur = calm[-1]
    panic_leg = []
    for i in range(25):
        cur *= 1.024 if i % 2 == 0 else 0.976
        panic_leg.append(cur)

    # Confirm panic is triggered at the end of panic_leg
    data_panic = _mock_market_data(calm + panic_leg, gld_boost=True)
    st_panic = _s50().get_live_stats("QQQ", "TQQQ", data=data_panic)
    assert st_panic["realized_vol"] > 0.31
    assert st_panic["vol_panic_next"] is True
    assert st_panic["s50_state_next"] == "DEFENSIVE"
    assert st_panic["target_leverage_next"] == pytest.approx(0.0)

    msg = bot.generate_s50_report(_s50(), shared_data=data_panic)
    assert "PANIC" in msg
    assert "Hold **GLD** during 0x Panic" in msg
    assert "100% GLD (0x Defensive)" in msg

    # Now append calm flat-ish bars until realized_vol lands strictly between 29% and 31%,
    # verifying hysteresis keeps vol_panic active, then further calm bars until <= 29%.
    extended = list(calm + panic_leg)
    for _ in range(30):
        extended.append(extended[-1] * 1.001)
    data_ext = _mock_market_data(extended, gld_boost=True)
    strat = _s50()
    strat.get_live_stats("QQQ", "TQQQ", data=data_ext)

    df = strat.df
    mid_band = df[(df["Realized_Vol"] > 0.29) & (df["Realized_Vol"] <= 0.31)]
    # Any execution row right after a mid-band close while already in panic must remain in panic
    for dt in mid_band.index:
        pos = df.index.get_loc(dt)
        if pos > 0 and pos + 1 < len(df) and df["vol_panic"].iloc[pos]:
            assert df["vol_panic"].iloc[pos + 1] is np.bool_(True) or df["vol_panic"].iloc[pos + 1] is True

    # By the end of 30 calm days, vol is far below 29% and panic has cleared
    assert strat.df_next["vol_panic"].iloc[-1] == False  # noqa: E712
    assert strat.df_next["s50_state"].iloc[-1] in ("BULL_3X", "WEAK_1X")


def test_run_bot_routes_to_both_webhooks_with_single_download(monkeypatch):
    closes = list(100.0 + np.arange(300) * 0.15)
    data = _mock_market_data(closes, gld_boost=True)
    idx = data.index
    vix = _bars([15.0] * len(closes), idx, spread=0.1)
    monkeypatch.setattr(sb, "DATA_CACHE", {
        "^NDX": _bars(closes, idx),
        "^GSPC": _bars(closes, idx),
        "^VIX": vix,
    })
    monkeypatch.setattr(sb, "SIGNAL_CACHE", {})
    monkeypatch.setattr(bot, "refresh_live_index_data", lambda: None)

    downloads = []
    def fake_download(tickers, *a, **k):
        downloads.append(tickers)
        return data

    sent = []
    def fake_send(url, msg, timeout=30):
        sent.append((url, msg))

    monkeypatch.setattr(bot, "_download_with_retry", fake_download)
    monkeypatch.setattr(bot, "send_discord_message", fake_send)
    monkeypatch.setenv("DISCORD_WEBHOOK", "https://example.invalid/primary")
    monkeypatch.setenv("DISCORD_WEBHOOK_S50", "https://example.invalid/s50")

    with pytest.raises(SystemExit) as exc:
        bot.run_bot()
    assert exc.value.code == 0

    assert len(downloads) == 1
    assert len(sent) == 2
    assert sent[0][0] == "https://example.invalid/primary"
    assert "Market Monitor Report" in sent[0][1]
    assert sent[1][0] == "https://example.invalid/s50"
    assert "SMA50 3-State Vol Monitor Report" in sent[1][1]


def test_run_bot_skips_s50_webhook_when_unset(monkeypatch):
    closes = list(100.0 + np.arange(300) * 0.15)
    data = _mock_market_data(closes)
    idx = data.index
    vix = _bars([15.0] * len(closes), idx, spread=0.1)
    monkeypatch.setattr(sb, "DATA_CACHE", {
        "^NDX": _bars(closes, idx),
        "^GSPC": _bars(closes, idx),
        "^VIX": vix,
    })
    monkeypatch.setattr(sb, "SIGNAL_CACHE", {})
    monkeypatch.setattr(bot, "refresh_live_index_data", lambda: None)
    monkeypatch.setattr(bot, "_download_with_retry", lambda *a, **k: data)

    sent = []
    monkeypatch.setattr(bot, "send_discord_message", lambda url, msg, timeout=30: sent.append((url, msg)))
    monkeypatch.setenv("DISCORD_WEBHOOK", "https://example.invalid/primary")
    monkeypatch.delenv("DISCORD_WEBHOOK_S50", raising=False)

    with pytest.raises(SystemExit) as exc:
        bot.run_bot()
    assert exc.value.code == 0
    assert len(sent) == 1
    assert sent[0][0] == "https://example.invalid/primary"
