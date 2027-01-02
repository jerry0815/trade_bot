import time
from pathlib import Path

import yfinance as yf
import pandas as pd
import numpy as np
from concurrent.futures import ThreadPoolExecutor

# On-disk cache of raw yfinance history, so backtests don't re-download every
# run. Populated lazily by get_cached_data and (in bulk) by backtest/fetch_data.py.
DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# ---------------------------------------------------------------------------
# Capital Gains Tax Rates (US defaults)
# Long-term: position held > 365 calendar days
# Short-term: position held <= 365 calendar days
# Set apply_tax=True on Backtester to enable post-tax simulation.
# ---------------------------------------------------------------------------
TAX_LONG_TERM_RATE  = 0.15   # 15% on gains held > 365 days
TAX_SHORT_TERM_RATE = 0.25   # 25% on gains held <= 365 days

# Global Caches
DATA_CACHE = {}
SIGNAL_CACHE = {}

# ---------------------------------------------------------------------------
# Download helper
# ---------------------------------------------------------------------------

def _download_with_retry(tickers, period="5y", start=None, max_retries=5, backoff=15):
    """Download yfinance data with exponential back-off retry.

    Returns a non-empty DataFrame or raises RuntimeError after all retries.
    """
    dl_kwargs = {"progress": False, "auto_adjust": False, "threads": False}
    if start is not None:
        dl_kwargs["start"] = start
    else:
        dl_kwargs["period"] = period

    data = pd.DataFrame()
    for attempt in range(1, max_retries + 1):
        try:
            data = yf.download(tickers, **dl_kwargs)
            if data is not None and not data.empty:
                return data
        except Exception as e:
            print(f"[yf.download] Exception during download: {e}")
            data = pd.DataFrame()

        if attempt < max_retries:
            print(
                f"[yf.download] Empty response or error for '{tickers}' "
                f"(attempt {attempt}/{max_retries}). Retrying in {backoff}s..."
            )
            time.sleep(backoff)
            backoff *= 2  # exponential back-off
    raise RuntimeError(
        f"[yf.download] Failed to download '{tickers}' after {max_retries} attempts. "
        "yfinance may be rate-limiting this runner."
    )

def _data_path(ticker):
    """On-disk CSV path for a ticker's raw history (caret stripped for the name)."""
    return DATA_DIR / f"{ticker.replace('^', '')}.csv"


def get_cached_data(ticker="^NDX", refresh=False, persist=True):
    """Fetches raw data once and caches it, in memory and on disk.

    Lookup order: in-memory cache -> data/<ticker>.csv -> yfinance download
    (which is then written to disk for next time). Pass refresh=True to force a
    fresh download and overwrite the saved file (e.g. to pick up new bars after
    market close). persist=False keeps a download in memory only, so a live
    run never rewrites the committed data/ snapshot.
    """
    if refresh:
        DATA_CACHE.pop(ticker, None)
        if ticker == "^VIX":
            SIGNAL_CACHE.clear()
        else:
            for k in [k for k in SIGNAL_CACHE if k[0] == ticker]:
                SIGNAL_CACHE.pop(k, None)

    if ticker not in DATA_CACHE:
        path = _data_path(ticker)
        if not refresh and path.exists():
            # Reuse the saved history — no network call.
            df = pd.read_csv(path, index_col=0, parse_dates=True)
        else:
            # Download from 1985 to ensure all indicators are fully warmed up,
            # then persist so future runs read from disk instead.
            df = _download_with_retry(ticker, start="1985-01-01", max_retries=3, backoff=5)
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            if df.empty:
                raise RuntimeError(f"Empty data returned for ticker '{ticker}'")
            if persist:
                DATA_DIR.mkdir(parents=True, exist_ok=True)
                df.to_csv(path)
        DATA_CACHE[ticker] = df
    return DATA_CACHE[ticker].copy()

def prep_base_indicators(df, vix_series, sma_window=200):
    """Applies VIX alignment, base indicators, ATR, and Borrow Rates to a dataframe."""

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    df = df.copy()

    # Align VIX
    df['VIX'] = vix_series
    df['VIX'] = df['VIX'].ffill()

    # 1. Base Indicators
    df['SMA'] = df['Close'].rolling(window=sma_window).mean()
    df['Daily_Return_1x'] = df['Close'].pct_change()

    # 2. Vectorized True Range
    df['Prev_Close'] = df['Close'].shift(1)
    df['HL'] = df['High'] - df['Low']
    df['HC'] = (df['High'] - df['Prev_Close']).abs()
    df['LC'] = (df['Low'] - df['Prev_Close']).abs()
    df['True_Range'] = df[['HL', 'HC', 'LC']].max(axis=1)
    df.loc[df['Prev_Close'].isna(), 'True_Range'] = df['HL']

    df['ATR'] = df['True_Range'].rolling(window=14).mean()

    # 3. Pre-compute Historic Borrow Rates
    years = df.index.year
    conditions = [
        years < 1990, years < 2000, years < 2008,
        years < 2016, years < 2022, years >= 2022
    ]
    choices = [0.09, 0.055, 0.04, 0.005, 0.015, 0.05]
    df['BR'] = np.select(conditions, choices, default=0.05)

    # 4. Next-day open execution columns
    # Open2Close: return earned when entering at today's open and holding to close
    # Overnight_Return: gap return from prior close to today's open (used on exit day)
    df['Open2Close']       = (df['Close'] - df['Open'])          / df['Open']
    df['Overnight_Return'] = (df['Open']  - df['Close'].shift(1)) / df['Close'].shift(1)

    return df

def get_cached_signals(ticker="^NDX", sma_window=200):
    """Calculates all indicators and borrow rates for the entire history once."""
    cache_key = (ticker, sma_window)

    if cache_key not in SIGNAL_CACHE:
        df = get_cached_data(ticker)
        vix_df = get_cached_data("^VIX")

        # Use our new shared helper function
        SIGNAL_CACHE[cache_key] = prep_base_indicators(df, vix_df['Close'], sma_window)

    return SIGNAL_CACHE[cache_key].copy()

def get_current_defensive_rotation(data):
    """
    Calculates the live 126-day momentum for KMLM, TLT, GLD, and SHY.
    Returns a dictionary of the momentums and the current winner.
    `data` should be a MultiIndex DataFrame from yfinance containing these tickers.
    """
    tickers = ["KMLM", "TLT", "GLD", "SHY"]
    momentums = {}
    
    for t in tickers:
        if isinstance(data.columns, pd.MultiIndex):
            # Try to get the close price for this ticker
            if t in data.columns.get_level_values(1):
                close_series = data.xs(t, axis=1, level=1)['Close'].dropna()
                if len(close_series) >= 126:
                    mom = (close_series.iloc[-1] / close_series.iloc[-126]) - 1
                    momentums[t] = float(mom)
                else:
                    momentums[t] = 0.0
            else:
                momentums[t] = 0.0
        else:
            momentums[t] = 0.0
            
    # Determine winner
    winner = "SHY"
    if momentums:
        winner = max(momentums, key=momentums.get)
        
    return {
        "momentums": momentums,
        "winner": winner
    }

def cache_clear():
    """
    Clears all in-memory data and signal caches.

    Call this whenever you change indicator parameters that are NOT part of the
    cache key (e.g., ATR period in prep_base_indicators, borrow rate table),
    or to force a fresh yfinance download after market close.

    Example:
        cache_clear()
        get_cached_signals('^NDX', sma_window=200)  # re-downloads + recomputes
    """
    DATA_CACHE.clear()
    SIGNAL_CACHE.clear()

class BaseStrategy:
    def __init__(self, name):
        self.name = name
        self.df = None

    def generate_signals(self, df):
        df = self._add_indicator_logic(df)
        if 'in_market' not in df.columns:
            raise ValueError(f"Strategy '{self.name}' failed to create 'in_market' column.")
        # trade counts are derived from the sliced test-period df inside Backtester,
        # not from the full history here — avoids the off-period double-count bug.
        return df, {}

    def _add_indicator_logic(self, df):
        raise NotImplementedError("Child strategies must implement _add_indicator_logic()")

    def get_live_stats(self, monitor_ticker="QQQ", leveraged_ticker="TQQQ", data=None):
        # 1. Use caller-supplied data (shared download) or fetch fresh with retry logic.
        if data is None:
            tickers = f"{monitor_ticker} {leveraged_ticker} ^VIX"
            data = _download_with_retry(tickers)

        # If multiple tickers were requested, yfinance returns a MultiIndex DataFrame (Price, Ticker)
        # We need to extract the 'Close', 'High', 'Low' etc. for each ticker
        if isinstance(data.columns, pd.MultiIndex):
            # df is for monitor_ticker
            df           = data.xs(monitor_ticker,   axis=1, level=1).dropna(subset=['Close']).copy()
            # leveraged_df is for leveraged_ticker
            leveraged_df = data.xs(leveraged_ticker, axis=1, level=1).dropna(subset=['Close']).copy()
            # vix is for ^VIX
            vix          = data.xs("^VIX",           axis=1, level=1).dropna(subset=['Close']).copy()
        else:
            # Fallback if only one ticker was somehow fetched
            df           = data.dropna(subset=['Close']).copy()
            leveraged_df = data.dropna(subset=['Close']).copy()
            vix          = data.dropna(subset=['Close']).copy()

        # Guard: ensure each ticker's slice actually has rows before proceeding
        missing = []
        if df.empty:           missing.append(monitor_ticker)
        if leveraged_df.empty: missing.append(leveraged_ticker)
        if vix.empty:          missing.append("^VIX")
        if missing:
            raise RuntimeError(
                f"[get_live_stats] Data is empty for: {missing}. "
                "This is likely a yfinance rate-limit issue — re-run the action or add a delay."
            )

        # 2. Process data
        base = prep_base_indicators(df, vix['Close'])
        self.df = self._add_indicator_logic(base)

        # in_market is the EXECUTION-day column: today's row is the position
        # held during today's session, decided on yesterday's close. A report
        # run after today's close needs the position for the NEXT open, so
        # re-run the logic with one placeholder next-trading-day row appended
        # (a copy of today's bar). Every decision for that row uses only
        # information up to today's close (signals are shifted by a day and
        # the stops read the lagged close), so the placeholder's own values
        # never matter and its in_market is exactly tomorrow's position.
        next_row = base.iloc[[-1]].copy()
        next_row.index = pd.DatetimeIndex([base.index[-1] + pd.offsets.BDay(1)], name=base.index.name)
        self.df_next = self._add_indicator_logic(pd.concat([base, next_row]))

        # 3. Count consecutive trading days in the current (held) position
        in_market_vals = self.df['in_market'].values
        current_state  = bool(in_market_vals[-1])
        next_state     = bool(self.df_next['in_market'].iloc[-1])
        streak = 0
        for v in reversed(in_market_vals):
            if bool(v) == current_state:
                streak += 1
            else:
                break
        # Derive the calendar date the current streak started
        state_since = self.df.index[-streak] if streak <= len(self.df) else self.df.index[0]

        # 4. Return the base report stats. "action" is what to hold from the
        # next open; "position" is what was held today.
        return {
            "qqq_price"      : float(self.df['Close'].iloc[-1].item()),
            "leveraged_price": float(leveraged_df['Close'].iloc[-1]),
            "action"               : "BUY/HOLD" if next_state else "SELL/CASH",
            "position"             : "invested" if current_state else "in cash",
            "signal_changed"       : next_state != current_state,
            "days_in_current_state": int(streak),
            "state_since"          : state_since.strftime("%Y-%m-%d"),
        }

    def _apply_trailing_stop(self, df, price=None):
        """
        Walks the already-computed (execution-day) in_market column day by
        day. Tracks the running peak Close since the most recent entry;
        forces an exit the day Close falls trailing_stop_pct below that
        peak, regardless of the trend signal. After a stop-triggered exit,
        forces in_market False for the next trailing_stop_cooldown_days
        trading days even if the trend signal says in-market again; normal
        trend-driven logic resumes once the cooldown elapses.

        price: optional Series to track the stop against (peak + breach).
        Defaults to df['Close']. DualSignalAgreement passes ^GSPC explicitly
        so the stop tracks the validated reference even when df['Close'] is
        an ETF (the live path) rather than the ^GSPC signal (the backtest).

        Lookahead-free by construction: in_market[i] is already the
        EXECUTION-day column, and _run_portfolio_math sells an exit day at
        TODAY'S OPEN, so the decision for day i may only use information
        available before day i's open -- i.e. close[i-1], never close[i].
        All three reads below (peak init on a fresh entry, the running peak
        update, and the breach comparison) use the SAME lagged close series.

        Precedence: when a trend-signal exit and a stop breach would both
        apply on the same day, the trend-signal exit wins (the `not desired`
        branch is checked first) and does NOT start a cooldown -- only a
        stop-triggered exit does.
        """
        trend_in_market = df['in_market'].to_numpy()
        close = (df['Close'] if price is None else price).to_numpy()
        close_lagged = np.roll(close, 1)
        if len(close_lagged):
            close_lagged[0] = close[0]
        n = len(df)
        final = np.zeros(n, dtype=bool)

        was_in = False
        peak = 0.0
        cooldown = 0

        for i in range(n):
            if cooldown > 0:
                final[i] = False
                cooldown -= 1
                was_in = False
                continue

            desired = trend_in_market[i]
            if not desired:
                final[i] = False
                was_in = False
                continue

            if not was_in:
                peak = close_lagged[i]
                was_in = True
                final[i] = True
                continue

            peak = max(peak, close_lagged[i])
            if close_lagged[i] < peak * (1 - self.trailing_stop_pct):
                final[i] = False
                was_in = False
                cooldown = self.trailing_stop_cooldown_days
            else:
                final[i] = True

        return pd.Series(final, index=df.index)

    def _apply_velocity_stop(self, df, price=None):
        """Fixed-window ("velocity") stop: exits when the reference price has
        fallen velocity_stop_pct within a trailing window of
        velocity_stop_window trading days, rather than from the running peak
        since entry. Two modes:
          - "rolling_max": breach when the lagged close is velocity_stop_pct
            below the MAX lagged close over the trailing window.
          - "point_to_point": breach when the lagged close is velocity_stop_pct
            below the lagged close velocity_stop_window trading days earlier.

        Lookahead-free by construction (same lag convention as
        _apply_trailing_stop): every read below uses close_lagged, i.e.
        close[i-1] and earlier, never close[i]. Cooldown and precedence match
        _apply_trailing_stop: a trend-signal exit wins over a breach on the
        same day and does NOT start a cooldown; only a stop breach does. The
        window spans the trailing price series regardless of entry date (a
        market-velocity measure); the stop only APPLIES while in a position,
        and never triggers on the entry day itself (mirrors the peak stop's
        hold-on-entry behavior)."""
        trend_in_market = df['in_market'].to_numpy()
        close = (df['Close'] if price is None else price).to_numpy()
        close_lagged = np.roll(close, 1)
        if len(close_lagged):
            close_lagged[0] = close[0]
        n = len(df)
        window = self.velocity_stop_window
        pct = self.velocity_stop_pct
        mode = self.velocity_stop_mode
        final = np.zeros(n, dtype=bool)

        was_in = False
        cooldown = 0
        for i in range(n):
            if cooldown > 0:
                final[i] = False
                cooldown -= 1
                was_in = False
                continue
            if not trend_in_market[i]:
                final[i] = False
                was_in = False
                continue
            if not was_in:
                was_in = True
                final[i] = True
                continue
            if mode == "point_to_point":
                j = i - window
                breached = j >= 0 and close_lagged[i] < close_lagged[j] * (1 - pct)
            else:  # rolling_max
                lo = max(0, i - window + 1)
                ref = close_lagged[lo:i + 1].max()
                breached = close_lagged[i] < ref * (1 - pct)
            if breached:
                final[i] = False
                was_in = False
                cooldown = self.velocity_stop_cooldown_days
            else:
                final[i] = True

        return pd.Series(final, index=df.index)

    def _trailing_stop_status(self, df, price=None):
        """Current stop state for live reporting. Re-walks the same peak/
        cooldown logic as _apply_trailing_stop over df['trend_in_market']
        (the pre-stop signal) and reads the final day. Separate walk by
        design, so _apply_trailing_stop stays untouched (its numbers are a
        regression gate). Returns a dict; all price fields are None when
        there is no live position to protect."""
        inactive = {"state": "inactive", "peak": None, "current": None,
                    "drop_pct": None, "distance_pct": None, "cooldown_left": None}
        if not getattr(self, "trailing_stop_pct", None) or "trend_in_market" not in df:
            return inactive
        trend = df["trend_in_market"].to_numpy()
        series = (df["Close"] if price is None else price)
        close = series.to_numpy()
        lag = np.roll(close, 1)
        if len(lag):
            lag[0] = close[0]
        n = len(df)
        pct = self.trailing_stop_pct
        was_in = False
        peak = 0.0
        cooldown = 0
        state = "inactive"
        cur_peak = None
        cur_cd = None
        for i in range(n):
            if cooldown > 0:
                cooldown -= 1
                was_in = False
                state, cur_peak, cur_cd = "cooldown", None, cooldown
                continue
            if not trend[i]:
                was_in = False
                state, cur_peak, cur_cd = "inactive", None, None
                continue
            if not was_in:
                peak = lag[i]
                was_in = True
                state, cur_peak, cur_cd = "holding", peak, None
                continue
            peak = max(peak, lag[i])
            if lag[i] < peak * (1 - pct):
                was_in = False
                cooldown = self.trailing_stop_cooldown_days
                state, cur_peak, cur_cd = "triggered", peak, self.trailing_stop_cooldown_days
            else:
                state, cur_peak, cur_cd = "holding", peak, None
        if state in ("cooldown", "inactive"):
            return {"state": state, "peak": None, "current": None,
                    "drop_pct": None, "distance_pct": None, "cooldown_left": cur_cd}
        current = float(close[-1])
        # cur_peak is the running max of the LAGGED close (yesterday-and-earlier),
        # the basis the stop's trigger actually decides on. `current` is today's
        # unlagged close, so on a fresh-high day current can exceed cur_peak. For
        # a human-facing report, fold today's close into the displayed peak so it
        # never reads "current above peak" with a positive "drop" -- the trigger
        # logic in _apply_trailing_stop is unaffected (it stays fully lagged).
        disp_peak = max(cur_peak, current)
        drop_pct = (current - disp_peak) / disp_peak * 100.0
        distance_pct = drop_pct - (-pct * 100.0)
        return {"state": state, "peak": float(disp_peak), "current": current,
                "drop_pct": drop_pct, "distance_pct": distance_pct, "cooldown_left": cur_cd}

class BuyAndHold(BaseStrategy):
    def __init__(self):
        super().__init__(name="Buy & Hold")

    def _add_indicator_logic(self, df):
        df = df.copy()
        df['in_market'] = True
        return df

class SMATrendFollowing(BaseStrategy):
    def __init__(self, sma_window=200, buffer_pct=None, atr_multiplier=2.5, t2_confirmation=False,
                 vix_threshold=None, atr_spike_multiplier=None, atr_spike_lookback=60,
                 sma_slope_lookback=None, trailing_stop_pct=None, trailing_stop_cooldown_days=20,
                 velocity_stop_pct=None, velocity_stop_window=30, velocity_stop_mode="rolling_max",
                 velocity_stop_cooldown_days=60):
        # We handle naming and initialization cleanly
        name = f"SMA {sma_window} - " + (f"Static {buffer_pct*100}% Buffer" if buffer_pct else f"ATR Buffer (x{atr_multiplier})")
        if t2_confirmation:
            name += " [T+2]"
        if vix_threshold:
            name += f" [VIX>{vix_threshold} bypass]"
        if atr_spike_multiplier:
            name += f" [ATR-spike x{atr_spike_multiplier} bypass]"
        if sma_slope_lookback:
            name += f" [SMA-slope {sma_slope_lookback}d re-entry filter]"
        if trailing_stop_pct:
            # One decimal place, not zero: at .0f two distinct stops (e.g. 0.075
            # and 0.08) would render to the same string and silently collide in
            # RollingBacktester's strategy-name-keyed columns.
            name += f" [Trailing Stop {trailing_stop_pct*100:.1f}%, cooldown {trailing_stop_cooldown_days}d]"
        if velocity_stop_pct:
            name += (f" [Velocity Stop {velocity_stop_pct*100:.1f}%/"
                     f"{velocity_stop_window}d {velocity_stop_mode}, "
                     f"cooldown {velocity_stop_cooldown_days}d]")
        super().__init__(name=name)
        self.sma_window = sma_window
        self.buffer_pct = buffer_pct
        self.atr_multiplier = atr_multiplier
        self.t2_confirmation = t2_confirmation
        # When set, T+2 confirmation is bypassed (signal acts same-day) on any
        # day the VIX close is above this threshold — the idea being that in a
        # genuine fast/severe selloff the directional signal isn't ambiguous,
        # so the 2-day confirmation delay costs more than it filters. Has no
        # effect unless t2_confirmation=True (nothing to bypass otherwise).
        # VIX data only exists from 1990 onward (see strat_backtest.py's
        # ^VIX cache) — for any date before that, df['VIX'] is NaN and the
        # comparison below is always False, so the bypass silently never
        # fires for pre-1990 history rather than erroring.
        self.vix_threshold = vix_threshold
        # Same bypass idea as vix_threshold, but keyed to realized volatility
        # computed from price data (ATR as a % of Close, relative to its own
        # trailing average) instead of the VIX index — this has full
        # historical coverage back to the start of the data (no 1990 floor),
        # so it can react to pre-VIX events like Black Monday 1987. Also has
        # no effect unless t2_confirmation=True. If both vix_threshold and
        # atr_spike_multiplier are set, either condition can trigger the
        # bypass on a given day (logical OR).
        self.atr_spike_multiplier = atr_spike_multiplier
        self.atr_spike_lookback = atr_spike_lookback
        # When set, a re-entry (buy) signal only fires if the SMA itself has
        # risen over the last N days — filters out re-entries during a bear-
        # market rally where price briefly pokes above the ATR band while the
        # underlying 200-day trend is still declining (dot-com's repeated
        # whipsaw losses being the motivating case). Only affects entries,
        # not exits — a declining SMA shouldn't make the strategy slower to
        # get OUT, only slower to get back IN on an unconfirmed reversal.
        self.sma_slope_lookback = sma_slope_lookback
        # When set, exits the position the day the signal-ticker's Close
        # falls trailing_stop_pct below its own running peak since the most
        # recent entry — independent of what the SMA/ATR trend signal says.
        # Measured against the unleveraged signal-ticker price (same series
        # the entry/exit band already watches), not the leveraged equity
        # curve: a given % threshold then means the same underlying move
        # regardless of leverage tier, instead of needing separate tuning
        # per leverage config. Acts immediately (bypasses t2_confirmation
        # unconditionally) — the whole point is reacting faster than the
        # slow trend signal, so gating it behind the same delay it exists
        # to route around would defeat the purpose. After a stop-triggered
        # exit, re-entry is blocked for trailing_stop_cooldown_days trading
        # days regardless of the trend signal, then normal signal-driven
        # entry logic resumes unmodified. A normal trend-signal-driven exit
        # does NOT start a cooldown — only a trailing-stop-triggered one
        # does. cooldown_days only matters when trailing_stop_pct is set.
        self.trailing_stop_pct = trailing_stop_pct
        self.trailing_stop_cooldown_days = trailing_stop_cooldown_days
        # Velocity (fixed-window) stop — mutually exclusive with the peak
        # trailing stop above; exits on a velocity_stop_pct drop within a
        # trailing velocity_stop_window-day window (see _apply_velocity_stop).
        self.velocity_stop_pct = velocity_stop_pct
        self.velocity_stop_window = velocity_stop_window
        self.velocity_stop_mode = velocity_stop_mode
        self.velocity_stop_cooldown_days = velocity_stop_cooldown_days

    def get_live_stats(self, monitor_ticker="QQQ", leveraged_ticker="TQQQ", data=None):
        # 1. Get the base data (pass shared pre-downloaded data if provided)
        stats = super().get_live_stats(monitor_ticker, leveraged_ticker, data=data)
        
        def _get_trend_for_day(idx):
            price = float(self.df['Close'].iloc[idx])
            sma = float(self.df['SMA'].iloc[idx])
            
            if self.buffer_pct:
                upper_bound = sma * (1 + self.buffer_pct)
                lower_bound = sma * (1 - self.buffer_pct)
            else:
                atr = float(self.df['ATR'].iloc[idx])
                upper_bound = sma + (atr * self.atr_multiplier)
                lower_bound = sma - (atr * self.atr_multiplier)
                
            if price > upper_bound:
                return "BULLISH", sma, upper_bound, lower_bound
            elif price < lower_bound:
                return "BEARISH", sma, upper_bound, lower_bound
            return "NEUTRAL", sma, upper_bound, lower_bound

        current_trend, current_sma, upper, lower = _get_trend_for_day(-1)
        previous_trend, _, _, _ = _get_trend_for_day(-2)
        
        stats.update({
            "current_sma": current_sma,
            "upper_bound": upper,
            "lower_bound": lower,
            "trend": current_trend,
            "previous_trend": previous_trend,
            "trend_changed": current_trend != previous_trend
        })
        
        return stats

    def _add_indicator_logic(self, df):
        """
        Overrides the hidden parent logic. Focuses strictly on creating the
        'in_market' column using specialized buffer-band logic.
        Vectorized for performance.
        """
        df = df.copy()

        # Always recompute SMA for this strategy's own window.
        # The cached df has SMA=200; if sma_window differs this would silently use the wrong line.
        df['SMA'] = df['Close'].rolling(window=self.sma_window).mean()
        # 1. Calculate bounds universally for the entire dataframe at once
        if self.buffer_pct:
            upper_bound = df['SMA'] * (1 + self.buffer_pct)
            lower_bound = df['SMA'] * (1 - self.buffer_pct)
        else:
            upper_bound = df['SMA'] + (df['ATR'] * self.atr_multiplier)
            lower_bound = df['SMA'] - (df['ATR'] * self.atr_multiplier)

        # 2. Identify the exact days the price breaks the bounds
        buy_signal_raw = df['Close'] > upper_bound
        sell_signal_raw = df['Close'] < lower_bound

        if self.sma_slope_lookback:
            # A rising SMA is required for a re-entry to count at all — this
            # gates buy_signal_raw itself, before T+2/volatility-bypass logic
            # ever sees it, so a filtered-out re-entry can't be confirmed or
            # bypassed into an actual entry either.
            sma_rising = df['SMA'] > df['SMA'].shift(self.sma_slope_lookback)
            buy_signal_raw = buy_signal_raw & sma_rising.fillna(False)

        if self.t2_confirmation:
            buy_signal_confirmed = buy_signal_raw.rolling(window=2).min() == 1
            sell_signal_confirmed = sell_signal_raw.rolling(window=2).min() == 1

            high_vol = None
            if self.vix_threshold:
                high_vol = df['VIX'] > self.vix_threshold
            if self.atr_spike_multiplier:
                atr_pct = df['ATR'] / df['Close']
                atr_pct_baseline = atr_pct.rolling(window=self.atr_spike_lookback, min_periods=20).mean()
                atr_spike = atr_pct > (atr_pct_baseline * self.atr_spike_multiplier)
                high_vol = atr_spike if high_vol is None else (high_vol | atr_spike)

            if high_vol is not None:
                # High-volatility days (by whichever measure(s) are enabled)
                # act on the raw (same-day) signal; everything else still
                # requires the normal 2-day confirmation.
                high_vol = high_vol.fillna(False)
                buy_signal = pd.Series(
                    np.where(high_vol, buy_signal_raw, buy_signal_confirmed), index=df.index
                ).astype(bool)
                sell_signal = pd.Series(
                    np.where(high_vol, sell_signal_raw, sell_signal_confirmed), index=df.index
                ).astype(bool)
            else:
                # Original path — byte-identical to pre-change behavior when
                # neither bypass is configured.
                buy_signal = buy_signal_confirmed
                sell_signal = sell_signal_confirmed
        else:
            buy_signal = buy_signal_raw
            sell_signal = sell_signal_raw

        # 3. Create a state tracker using np.nan (float) to avoid object dtype warnings
        state = pd.Series(np.nan, index=df.index)

        # 4. Map our signals to 1.0 (True) and 0.0 (False)
        state.loc[buy_signal] = 1.0
        state.loc[sell_signal] = 0.0

        # 5. Calculate initial state as a 1.0 or 0.0
        initial_state_bool = df['Close'].iloc[0] >= lower_bound.iloc[0]
        initial_state_val = 1.0 if initial_state_bool else 0.0

        # 6. Forward fill the numeric state
        raw_signal = state.ffill().fillna(initial_state_val)

        # 7. Shift the signal by 1 day and strictly cast to bool
        df['in_market'] = raw_signal.shift(1).fillna(initial_state_val).astype(bool)

        # 8. Trailing-stop overlay (opt-in). Must run AFTER the vectorized
        # state machine above, not fused into it: the trailing stop's peak
        # tracking depends on when THIS overlay itself last opened a
        # position, which depends on its own prior output — inherently
        # sequential, unlike the band/T+2/bypass logic above.
        if self.trailing_stop_pct:
            df['in_market'] = self._apply_trailing_stop(df)
        elif self.velocity_stop_pct:
            df['in_market'] = self._apply_velocity_stop(df)

        return df


class VolTargetLeverage(SMATrendFollowing):
    """Vol-targeted leverage on top of the binary SMA+ATR trend rule. Keeps
    SMATrendFollowing's entry/exit (in_market) EXACTLY and only replaces the
    fixed leverage with target-vol sizing while in-market:

        L_t = clamp(target_vol / realized_vol_t, l_min, l_max)

    where realized_vol_t is the trailing vol_window-day annualized vol of the
    underlying, shifted one day so today's leverage uses only data through
    yesterday. Out of market -> 0x (the hard crash exit is unchanged). The
    idea: allow >3x in unusually calm strong uptrends (l_max>3), the one
    leverage direction the cash-rotating trend rule does not already cover."""

    def __init__(self, target_vol=0.45, l_min=1.0, l_max=3.0, vol_window=20,
                 sma_window=200, atr_multiplier=2.5):
        super().__init__(sma_window=sma_window, atr_multiplier=atr_multiplier)
        self.name = (f"Vol-Target Leverage (tgt {target_vol:.0%}, "
                     f"{l_min}-{l_max}x, {vol_window}d vol)")
        self.target_vol = target_vol
        self.l_min = l_min
        self.l_max = l_max
        self.vol_window = vol_window

    @staticmethod
    def _size_leverage(close, in_market, target_vol, l_min, l_max, vol_window):
        """Pure vol-target sizing -> per-day target_leverage array. Lookahead-
        free: realized vol is shifted one day. 0 where out of market or where
        vol is undefined (warm-up)."""
        realized_vol = close.pct_change().rolling(vol_window).std() * np.sqrt(252)
        realized_vol = realized_vol.shift(1)
        with np.errstate(divide="ignore", invalid="ignore"):
            target = (target_vol / realized_vol).clip(lower=l_min, upper=l_max)
        invested = in_market.to_numpy(dtype=bool) & realized_vol.notna().to_numpy()
        lev = np.where(invested, target.to_numpy(), 0.0)
        return np.nan_to_num(lev, nan=0.0)

    def _add_indicator_logic(self, df):
        df = super()._add_indicator_logic(df)   # sets df['in_market'] (shifted)
        df['target_leverage'] = self._size_leverage(
            df['Close'], df['in_market'], self.target_vol,
            self.l_min, self.l_max, self.vol_window)
        df['in_market'] = df['target_leverage'] > 0
        return df


class DualSignalAgreement(BaseStrategy):
    """Requires ^NDX and ^GSPC's independent SMA+ATR trend signals to agree
    before flipping state — an alternative to T+2's temporal-persistence
    filter that instead requires cross-signal confirmation. If the two
    signals disagree, or either sits in its own neutral zone, holds the
    prior state (mirrors the existing neutral-zone hold behavior)."""

    def __init__(self, sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                 trailing_stop_pct=None, trailing_stop_cooldown_days=60,
                 velocity_stop_pct=None, velocity_stop_window=30, velocity_stop_mode="rolling_max",
                 velocity_stop_cooldown_days=60):
        name = f"Dual-Signal Agreement (ATR x{atr_multiplier})"
        if t2_confirmation:
            name += " [T+2]"
        if trailing_stop_pct:
            name += (f" [Trailing Stop {trailing_stop_pct*100:.1f}%, "
                     f"cooldown {trailing_stop_cooldown_days}d]")
        if velocity_stop_pct:
            name += (f" [Velocity Stop {velocity_stop_pct*100:.1f}%/"
                     f"{velocity_stop_window}d {velocity_stop_mode}, "
                     f"cooldown {velocity_stop_cooldown_days}d]")
        super().__init__(name=name)
        self.sma_window = sma_window
        self.atr_multiplier = atr_multiplier
        self.t2_confirmation = t2_confirmation
        self.trailing_stop_pct = trailing_stop_pct
        self.trailing_stop_cooldown_days = trailing_stop_cooldown_days
        self.velocity_stop_pct = velocity_stop_pct
        self.velocity_stop_window = velocity_stop_window
        self.velocity_stop_mode = velocity_stop_mode
        self.velocity_stop_cooldown_days = velocity_stop_cooldown_days

    def _trend_state(self, ticker):
        sig_df = get_cached_signals(ticker, self.sma_window)
        upper = sig_df['SMA'] + sig_df['ATR'] * self.atr_multiplier
        lower = sig_df['SMA'] - sig_df['ATR'] * self.atr_multiplier
        bullish = sig_df['Close'] > upper
        bearish = sig_df['Close'] < lower
        return bullish, bearish

    def _add_indicator_logic(self, df):
        df = df.copy()
        ndx_bull, ndx_bear = self._trend_state("^NDX")
        gspc_bull, gspc_bear = self._trend_state("^GSPC")

        # Align both tickers' independently-computed signals onto this call's
        # date index — ^NDX and ^GSPC don't necessarily share an identical
        # trading calendar. ffill carries the last known state across any
        # gap; fillna(False) covers a leading gap ffill can't fill.
        ndx_bull = ndx_bull.reindex(df.index).ffill().fillna(False)
        ndx_bear = ndx_bear.reindex(df.index).ffill().fillna(False)
        gspc_bull = gspc_bull.reindex(df.index).ffill().fillna(False)
        gspc_bear = gspc_bear.reindex(df.index).ffill().fillna(False)

        buy_signal = ndx_bull & gspc_bull
        sell_signal = ndx_bear & gspc_bear

        if self.t2_confirmation:
            buy_signal = buy_signal.rolling(window=2).min() == 1
            sell_signal = sell_signal.rolling(window=2).min() == 1

        state = pd.Series(np.nan, index=df.index)
        state.loc[buy_signal] = 1.0
        state.loc[sell_signal] = 0.0
        initial_state_val = 1.0 if bool(ndx_bull.iloc[0] and gspc_bull.iloc[0]) else 0.0
        raw_signal = state.ffill().fillna(initial_state_val)
        df['in_market'] = raw_signal.shift(1).fillna(initial_state_val).astype(bool)
        if self.trailing_stop_pct:
            # Preserve the pre-stop dual-signal column so the live status
            # helper can re-walk it; track the stop against ^GSPC (the
            # validated reference), reindexed to this df's calendar.
            df['trend_in_market'] = df['in_market'].copy()
            gspc_close = get_cached_signals("^GSPC")["Close"].reindex(df.index).ffill()
            df['in_market'] = self._apply_trailing_stop(df, price=gspc_close)
        elif self.velocity_stop_pct:
            df['trend_in_market'] = df['in_market'].copy()
            gspc_close = get_cached_signals("^GSPC")["Close"].reindex(df.index).ffill()
            df['in_market'] = self._apply_velocity_stop(df, price=gspc_close)
        return df

    def get_live_stats(self, monitor_ticker="QQQ", leveraged_ticker="TQQQ", data=None):
        stats = super().get_live_stats(monitor_ticker, leveraged_ticker, data=data)
        # self.df now carries in_market (post-stop) and, when the stop is on,
        # trend_in_market (pre-stop). action in `stats` already reflects the
        # post-stop column, i.e. D's verdict.
        # Stop status as of the next open (df_next), so a breach at today's
        # close reads "triggered" in tonight's report, matching "action".
        gspc_close = get_cached_signals("^GSPC")["Close"].reindex(self.df_next.index).ffill()
        # The placeholder row stands for "after today's close": show today's
        # close there, never a later bar the index cache may already hold.
        gspc_close.iloc[-1] = gspc_close.iloc[-2]
        stats["trailing_stop"] = self._trailing_stop_status(self.df_next, price=gspc_close)
        return stats

def partial_exit(inm, keep=1/3, hold=20):
    """A2 staged exit. Maps an execution-day in_market series to a per-day
    exposure fraction f in {0, keep, 1}.

    Day 0 is the first False after a True (the exit day): sell 1 - keep at
    that open and keep `keep`. If in_market turns True again on days 1..hold-1,
    exposure returns to 1 that day (in_market is already the execution-day
    column, so that is the open after the re-entry signal). Further exit
    signals inside the window do not clear the remainder early. On day `hold`
    the remainder is sold, whatever the trend state is.
    """
    return partial_exit_days(inm, keep=keep, hold=hold)[0]


def partial_exit_days(inm, keep=1/3, hold=20):
    """partial_exit plus the A2 day counter: k[i] is the day number inside the
    staged-exit window (0 = exit day, hold = remainder sold), -1 outside it."""
    inm = np.asarray(inm, bool)
    out = np.zeros(len(inm))
    days = np.full(len(inm), -1, dtype=int)
    k = -1
    for i in range(len(inm)):
        if inm[i]:
            out[i] = 1.0
            k = -1
        else:
            if i > 0 and out[i - 1] == 1.0:
                k = 0
            elif k >= 0:
                k += 1
            out[i] = keep if 0 <= k < hold else 0.0
            days[i] = k
            if k >= hold:
                k = -1
    return out, days


class StagedExitDualSignal(DualSignalAgreement):
    """Dual-signal agreement (config C, or D with the trailing stop) with the
    A2 staged exit on top: on an exit keep 1/3 for up to 20 trading days and
    buy back to full if the signal re-enters inside that window.

    Optional `exit_vol_gate` (e.g. 0.28 for taxable accounts): while invested,
    only initiate the A2 staged exit on a dual-signal breakdown when the
    prior-close annualized realized volatility of `exit_vol_ticker` (^NDX)
    exceeds `exit_vol_gate`. Low-volatility dips below the lower band are held
    through without realizing capital-gains taxes. Once an exit starts, the
    standard A2 countdown runs to completion unless the dual signal re-enters.

    Leaves the engine untouched: the strategy emits target_leverage = L * f
    and in_market = target_leverage > 0. The pre-A2 column is kept as
    base_in_market for live reporting."""

    def __init__(self, *args, leverage=3.0, keep=1/3, hold=20,
                 exit_vol_gate=None, exit_vol_window=20, exit_vol_ticker="^NDX",
                 **kwargs):
        super().__init__(*args, **kwargs)
        self.leverage = leverage
        self.keep = keep
        self.hold = hold
        self.exit_vol_gate = float(exit_vol_gate) if exit_vol_gate is not None else None
        self.exit_vol_window = int(exit_vol_window)
        self.exit_vol_ticker = exit_vol_ticker
        if self.exit_vol_gate is not None:
            self.name += f" [VolGate>{self.exit_vol_gate*100:.0f}%]"
        self.name += f" [A2 keep {keep:.2f}/{hold}d]"

    def _add_indicator_logic(self, df):
        df = super()._add_indicator_logic(df)
        raw_inm = df['in_market'].to_numpy(dtype=bool)
        df['raw_dual_in_market'] = raw_inm.copy()

        if self.exit_vol_gate is not None:
            vol_close = get_cached_signals(self.exit_vol_ticker, self.sma_window)['Close']
            rvol_series = vol_close.pct_change().rolling(self.exit_vol_window).std() * np.sqrt(252.0)
            rvol_aligned = rvol_series.reindex(df.index).ffill()
            rvol_exec = rvol_aligned.shift(1).to_numpy(dtype=float)

            eff = np.zeros(len(raw_inm), dtype=bool)
            if len(raw_inm) > 0:
                eff[0] = raw_inm[0]
            for i in range(1, len(raw_inm)):
                if raw_inm[i]:
                    eff[i] = True
                elif eff[i - 1]:
                    rv = rvol_exec[i]
                    eff[i] = False if (np.isnan(rv) or rv > self.exit_vol_gate) else True
                else:
                    eff[i] = False

            df['exit_vol'] = rvol_aligned
            df['vol_gate_held'] = (~raw_inm) & eff
            effective_inm = eff
        else:
            df['exit_vol'] = np.nan
            df['vol_gate_held'] = False
            effective_inm = raw_inm

        df['base_in_market'] = effective_inm.copy()
        f, days = partial_exit_days(effective_inm, keep=self.keep, hold=self.hold)
        df['a2_fraction'] = f
        df['a2_day'] = days
        df['target_leverage'] = self.leverage * f
        df['in_market'] = df['target_leverage'] > 0
        return df

    def _a2_level(self, f):
        """Buckets an exposure fraction into "full" / "partial" / "cash"
        (exact float compares are fragile for keep=1/3)."""
        if f >= 1.0 - 1e-9:
            return "full"
        if f <= 1e-9:
            return "cash"
        return "partial"

    def get_live_stats(self, monitor_ticker="QQQ", leveraged_ticker="TQQQ", data=None):
        stats = super().get_live_stats(monitor_ticker, leveraged_ticker, data=data)
        # Base stats were derived from in_market, which for this class is
        # target_leverage > 0: the 1/3 hold would read as "invested" and the
        # 2/3 sale on the exit day as "no change". Re-derive the report fields
        # from the A2 exposure fraction instead, and keep the pre-A2 signal
        # (base_in_market, post-trailing-stop / post-vol-gate) under base_* keys.
        f_today = float(self.df['a2_fraction'].iloc[-1])
        f_next = float(self.df_next['a2_fraction'].iloc[-1])
        k_today = int(self.df['a2_day'].iloc[-1])
        k_next = int(self.df_next['a2_day'].iloc[-1])
        lvl_today, lvl_next = self._a2_level(f_today), self._a2_level(f_next)

        # What the next open does, from today's held fraction to the next one.
        if lvl_next == lvl_today:
            a2_state = {"full": "full", "partial": "window", "cash": "cash"}[lvl_next]
        elif lvl_today == "full":
            # keep > 0 always lands on "partial" (day 0); keep == 0 sells all.
            a2_state = "exit" if lvl_next == "partial" else "sell_all"
        elif lvl_today == "partial":
            a2_state = "rebuy" if lvl_next == "full" else "final"
        else:
            a2_state = "entry" if lvl_next == "full" else "partial_entry"

        base_today = bool(self.df['base_in_market'].iloc[-1])
        base_next = bool(self.df_next['base_in_market'].iloc[-1])
        # Duration of the base (pre-A2) signal: "how long has the signal been
        # out" is the useful number, not how long the 1/3 has been held.
        base_vals = self.df['base_in_market'].values
        streak = 0
        for v in reversed(base_vals):
            if bool(v) == base_today:
                streak += 1
            else:
                break
        label = {"full": "invested", "partial": "partial", "cash": "in cash"}
        exit_vol_now = float(self.df['exit_vol'].iloc[-1]) if pd.notna(self.df['exit_vol'].iloc[-1]) else float("nan")
        stats.update({
            "action": {"full": "BUY/HOLD", "partial": "PARTIAL", "cash": "SELL/CASH"}[lvl_next],
            "position": label[lvl_today],
            # A trade happens at the next open whenever the fraction changes
            # (sell 2/3, buy back, sell the last 1/3, fresh entry).
            "signal_changed": lvl_next != lvl_today,
            "days_in_current_state": int(streak),
            "state_since": self.df.index[-streak].strftime("%Y-%m-%d"),
            "a2_state": a2_state,
            "a2_fraction_today": f_today,
            "a2_fraction_next": f_next,
            "a2_day_today": k_today,
            "a2_day_next": k_next,
            "a2_keep": self.keep,
            "a2_hold": self.hold,
            "target_leverage_next": float(self.df_next['target_leverage'].iloc[-1]),
            "base_action": "BUY/HOLD" if base_next else "SELL/CASH",
            "base_position": "invested" if base_today else "in cash",
            "base_signal_changed": base_next != base_today,
            "exit_vol_gate": self.exit_vol_gate,
            "exit_vol_window": self.exit_vol_window,
            "exit_vol_now": exit_vol_now,
            "vol_gate_held_today": bool(self.df['vol_gate_held'].iloc[-1]),
            "vol_gate_held_next": bool(self.df_next['vol_gate_held'].iloc[-1]),
            "raw_dual_in_market_next": bool(self.df_next['raw_dual_in_market'].iloc[-1]),
        })
        return stats


class DynamicLeverageTrend(BaseStrategy):
    """Single-signal 3-gear leverage: one index's SMA+ATR band maps to
    {3x above the upper band, `middle_gear` inside the band, 0x below the
    lower band}. Unlike the binary rule, the neutral band is a defined
    reduced-exposure sleeve rather than a 'hold prior position' state.
    Signal is shifted one day for next-day-open execution (lookahead-free).

    Consumes the SMA/ATR band already present on the passed frame (the
    Backtester's 200-day signal feed via get_cached_signals) rather than
    recomputing it — this strategy has no sma_window or signal_ticker of
    its own; the signal ticker and band window are both controlled by the
    Backtester (its own signal_ticker arg and its 200-day get_cached_signals
    feed), not by this class."""

    def __init__(self, middle_gear, atr_multiplier=2.5):
        super().__init__(name=f"Dynamic-Leverage 3-Gear (mid {middle_gear}x, "
                              f"ATR x{atr_multiplier})")
        self.middle_gear = float(middle_gear)
        self.atr_multiplier = atr_multiplier

    def _add_indicator_logic(self, df):
        df = df.copy()
        upper = df['SMA'] + df['ATR'] * self.atr_multiplier
        lower = df['SMA'] - df['ATR'] * self.atr_multiplier
        bull = df['Close'] > upper
        bear = df['Close'] < lower

        # State BEFORE the execution shift: 3x bull, middle in-band, 0 bear.
        state = np.where(bull, 3.0, np.where(bear, 0.0, self.middle_gear))
        state = pd.Series(state, index=df.index)

        # Seed initial exposure from the first day's own state, then shift 1
        # day so today's exposure is decided by yesterday's close.
        initial = float(state.iloc[0])
        df['target_leverage'] = state.shift(1).fillna(initial).astype(float)
        df['in_market'] = df['target_leverage'] > 0
        return df


class SMA50ThreeStateVol(BaseStrategy):
    """Medium-horizon 3-state volatility-gated trend strategy for ^NDX / QQQ.

    Designed for tax-advantaged (0% capital-gains tax) accounts:
      - Trend band: SMA(50) +/- 1.0 * ATR(14) with hysteresis (holds prior
        trend state while Close remains inside the channel).
      - PureEcho 3-state volatility FSM (strictly shifted 1 day, zero delayed
        panic entries vs classic Vol20):
          * CALM -> PANIC whenever Vol20 > vol_exit (31%).
          * PANIC -> CALM when Vol20 <= vol_reenter (29%); else -> ECHO_CLEARED
            when short_vol_clear is set and Vol10 <= short_vol_clear (22%),
            releasing stale 20-day boxcar echo once recent volatility has calmed.
          * ECHO_CLEARED -> CALM when Vol20 <= vol_reenter (29%); else -> PANIC
            when Vol10 > short_vol_enter (24%) if a second crash wave erupts.
        (Set short_vol_clear=None to revert to classic 2-state Vol20 hysteresis.)
      - 3-state target exposure (executed at next open, strictly lookahead-free):
          * DEFENSIVE (0x): volatility regime is PANIC (regardless of trend)
          * BULL_3X   (3x): CALM or ECHO_CLEARED AND bullish trend -> TQQQ
          * WEAK_1X   (1x): CALM or ECHO_CLEARED AND weak trend    -> QQQ
    """

    def __init__(self, sma_window=50, atr_multiplier=1.0, vol_window=20,
                 vol_exit=0.31, vol_reenter=0.29,
                 short_vol_window=10, short_vol_enter=0.24, short_vol_clear=0.22,
                 bull_leverage=3.0, weak_leverage=1.0):
        echo_tag = (
            f", PureEcho V{int(short_vol_window)} "
            f"{short_vol_enter*100:.0f}/{short_vol_clear*100:.0f}%"
            if short_vol_clear is not None else ""
        )
        super().__init__(
            name=(f"SMA {sma_window} 3-State Vol (ATR x{atr_multiplier}, "
                  f"Vol{vol_window} {vol_exit*100:.0f}/{vol_reenter*100:.0f}%{echo_tag})")
        )
        self.sma_window = int(sma_window)
        self.atr_multiplier = float(atr_multiplier)
        self.vol_window = int(vol_window)
        self.vol_exit = float(vol_exit)
        self.vol_reenter = float(vol_reenter)
        self.short_vol_window = int(short_vol_window)
        self.short_vol_enter = float(short_vol_enter) if short_vol_enter is not None else None
        self.short_vol_clear = float(short_vol_clear) if short_vol_clear is not None else None
        self.bull_leverage = float(bull_leverage)
        self.weak_leverage = float(weak_leverage)

    def _add_indicator_logic(self, df):
        df = df.copy()
        df['SMA'] = df['Close'].rolling(window=self.sma_window).mean()
        upper = df['SMA'] + df['ATR'] * self.atr_multiplier
        lower = df['SMA'] - df['ATR'] * self.atr_multiplier
        df['Upper_Band'] = upper
        df['Lower_Band'] = lower

        # Trend hysteresis state decided at day t close, executed at day t+1 open.
        buy = df['Close'] > upper
        sell = df['Close'] < lower
        raw_trend = pd.Series(np.nan, index=df.index, dtype=float)
        raw_trend.loc[buy] = 1.0
        raw_trend.loc[sell] = 0.0
        init_val = 1.0 if (pd.notna(lower.iloc[0]) and df['Close'].iloc[0] >= lower.iloc[0]) else 0.0
        raw_trend = raw_trend.ffill().fillna(init_val)
        trend_bull = raw_trend.shift(1).fillna(init_val).astype(bool).to_numpy()

        # Annualized realized volatilities at day t close, executed at t+1 open.
        rets = df['Close'].pct_change()
        rvol_close = rets.rolling(self.vol_window).std() * np.sqrt(252.0)
        svol_close = rets.rolling(self.short_vol_window).std() * np.sqrt(252.0)
        df['Realized_Vol'] = rvol_close
        df['Short_Vol'] = svol_close
        rvol_exec = rvol_close.shift(1).to_numpy(dtype=float)
        svol_exec = svol_close.shift(1).to_numpy(dtype=float)

        use_echo = (self.short_vol_clear is not None and self.short_vol_enter is not None)

        n = len(df)
        vol_panic = np.zeros(n, dtype=bool)
        vol_regimes = np.full(n, "CALM", dtype=object)
        target_lev = np.zeros(n, dtype=float)
        states = np.full(n, "DEFENSIVE", dtype=object)

        # 0 = CALM, 1 = PANIC, 2 = ECHO_CLEARED
        fsm = 0
        for i in range(n):
            rv = rvol_exec[i]
            sv = svol_exec[i]
            if np.isnan(rv) or (use_echo and np.isnan(sv)):
                continue
            if fsm == 0:
                if rv > self.vol_exit:
                    fsm = 1
            elif fsm == 1:
                if rv <= self.vol_reenter:
                    fsm = 0
                elif use_echo and sv <= self.short_vol_clear:
                    fsm = 2
            else:  # ECHO_CLEARED
                if rv <= self.vol_reenter:
                    fsm = 0
                elif use_echo and sv > self.short_vol_enter:
                    fsm = 1

            is_panic = (fsm == 1)
            vol_panic[i] = is_panic
            vol_regimes[i] = "PANIC" if fsm == 1 else ("ECHO_CLEARED" if fsm == 2 else "CALM")
            if is_panic:
                target_lev[i] = 0.0
                states[i] = "DEFENSIVE"
            elif trend_bull[i]:
                target_lev[i] = self.bull_leverage
                states[i] = "BULL_3X"
            else:
                target_lev[i] = self.weak_leverage
                states[i] = "WEAK_1X"

        df['trend_bull'] = trend_bull
        df['vol_panic'] = vol_panic
        df['vol_regime'] = vol_regimes
        df['s50_state'] = states
        df['target_leverage'] = target_lev
        df['in_market'] = df['target_leverage'] > 0
        return df

    def get_live_stats(self, monitor_ticker="QQQ", leveraged_ticker="TQQQ", data=None):
        stats = super().get_live_stats(monitor_ticker, leveraged_ticker, data=data)

        state_today = str(self.df['s50_state'].iloc[-1])
        state_next = str(self.df_next['s50_state'].iloc[-1])

        # Streak of the exact 3-state regime currently held (BULL_3X / WEAK_1X / DEFENSIVE)
        state_vals = self.df['s50_state'].values
        streak = 0
        for v in reversed(state_vals):
            if str(v) == state_today:
                streak += 1
            else:
                break
        state_since = self.df.index[-streak] if streak <= len(self.df) else self.df.index[0]

        price = float(self.df['Close'].iloc[-1])
        sma = float(self.df['SMA'].iloc[-1])
        atr = float(self.df['ATR'].iloc[-1])
        upper = float(self.df['Upper_Band'].iloc[-1])
        lower = float(self.df['Lower_Band'].iloc[-1])
        if price > upper:
            band_pos = "ABOVE_UPPER"
        elif price < lower:
            band_pos = "BELOW_LOWER"
        else:
            band_pos = "INSIDE_BAND"

        rvol_now = float(self.df['Realized_Vol'].iloc[-1])
        rvol_prev = float(self.df['Realized_Vol'].iloc[-2]) if len(self.df) >= 2 else float("nan")
        svol_now = float(self.df['Short_Vol'].iloc[-1])
        svol_prev = float(self.df['Short_Vol'].iloc[-2]) if len(self.df) >= 2 else float("nan")

        action_map = {"BULL_3X": "BUY/HOLD 3X", "WEAK_1X": "HOLD 1X", "DEFENSIVE": "SELL/DEFENSIVE"}
        pos_map = {"BULL_3X": "3x leveraged", "WEAK_1X": "1x unleveraged", "DEFENSIVE": "defensive"}

        stats.update({
            "action": action_map[state_next],
            "position": pos_map[state_today],
            "signal_changed": state_next != state_today,
            "days_in_current_state": int(streak),
            "state_since": state_since.strftime("%Y-%m-%d"),
            "s50_state_today": state_today,
            "s50_state_next": state_next,
            "target_leverage_today": float(self.df['target_leverage'].iloc[-1]),
            "target_leverage_next": float(self.df_next['target_leverage'].iloc[-1]),
            "current_sma": sma,
            "current_atr": atr,
            "upper_bound": upper,
            "lower_bound": lower,
            "band_position": band_pos,
            "trend_bull_today": bool(self.df['trend_bull'].iloc[-1]),
            "trend_bull_next": bool(self.df_next['trend_bull'].iloc[-1]),
            "realized_vol": rvol_now,
            "prev_realized_vol": rvol_prev,
            "vol_exit": self.vol_exit,
            "vol_reenter": self.vol_reenter,
            "short_realized_vol": svol_now,
            "prev_short_realized_vol": svol_prev,
            "short_vol_window": self.short_vol_window,
            "short_vol_enter": self.short_vol_enter,
            "short_vol_clear": self.short_vol_clear,
            "vol_panic_today": bool(self.df['vol_panic'].iloc[-1]),
            "vol_panic_next": bool(self.df_next['vol_panic'].iloc[-1]),
            "vol_regime_today": str(self.df['vol_regime'].iloc[-1]),
            "vol_regime_next": str(self.df_next['vol_regime'].iloc[-1]),
        })
        return stats

class VolatilityFilter(BaseStrategy):
    def __init__(self, name="VIX Filter (<25)", vix_threshold=25):
        super().__init__(name)
        self.vix_threshold = vix_threshold

    def _add_indicator_logic(self, df):
        df = df.copy()

        # 1. Generate the signal based on today's closing VIX
        raw_signal = df['VIX'] < self.vix_threshold

        # 2. Shift by 1 day — today's VIX determines tomorrow's exposure.
        #    fillna(False) ensures the first row doesn't flip in on stale NaN.
        shifted = raw_signal.shift(1)
        df['in_market'] = np.where(shifted.isna(), False, shifted).astype(bool)

        return df

class EMACrossover(BaseStrategy):
    def __init__(self, name="EMA 50/200 Cross", fast_period=50, slow_period=200,
                 t2_confirmation=False, atr_multiplier=None):
        if atr_multiplier:
            name += f" (ATR x{atr_multiplier})"
        if t2_confirmation:
            name += " [T+2]"
        super().__init__(name)
        self.fast = fast_period
        self.slow = slow_period
        self.t2_confirmation = t2_confirmation
        self.atr_multiplier = atr_multiplier

    def _add_indicator_logic(self, df):
        df = df.copy()

        fast_ema = df['Close'].ewm(span=self.fast, adjust=False).mean()
        slow_ema = df['Close'].ewm(span=self.slow, adjust=False).mean()

        if self.atr_multiplier or self.t2_confirmation:
            # Enhanced path: ATR dead-zone and/or T+2 confirmation requested.
            # Treat "fast above slow (by more than the ATR band, if set)"
            # and "fast below slow (by more than the band)" as independent
            # buy/sell events, each optionally 2-day-confirmed, then
            # forward-fill state — mirrors SMATrendFollowing's pattern and
            # gives symmetric confirmation on both entry and exit (a naive
            # rolling-min on the raw crossover boolean would confirm entry
            # over 2 days but exit after just 1).
            if self.atr_multiplier:
                spread = fast_ema - slow_ema
                buy_signal = spread > (df['ATR'] * self.atr_multiplier)
                sell_signal = spread < -(df['ATR'] * self.atr_multiplier)
            else:
                buy_signal = fast_ema > slow_ema
                sell_signal = fast_ema <= slow_ema

            if self.t2_confirmation:
                buy_signal = buy_signal.rolling(window=2).min() == 1
                sell_signal = sell_signal.rolling(window=2).min() == 1

            state = pd.Series(np.nan, index=df.index)
            state.loc[buy_signal] = 1.0
            state.loc[sell_signal] = 0.0
            initial_state_val = 1.0 if fast_ema.iloc[0] > slow_ema.iloc[0] else 0.0
            raw_signal = state.ffill().fillna(initial_state_val)
            df['in_market'] = raw_signal.shift(1).fillna(initial_state_val).astype(bool)
        else:
            # Original path — byte-identical to pre-change behavior when
            # neither knob is set. Do not merge this with the branch above;
            # this exact duplication is what guarantees Tables 1-3's
            # already-published EMA numbers cannot shift.
            raw_signal = fast_ema > slow_ema
            shifted = raw_signal.shift(1)
            df['in_market'] = np.where(shifted.isna(), False, shifted).astype(bool)
        return df

class RSIMeanReversion(BaseStrategy):
    def __init__(self, name="RSI Mean Reversion", rsi_period=14, buy_thresh=30, sell_thresh=70):
        super().__init__(name)
        self.rsi_period = rsi_period
        self.buy_thresh = buy_thresh
        self.sell_thresh = sell_thresh


    def _add_indicator_logic(self, df):
        df = df.copy()

        delta = df['Close'].diff()
        gain = (delta.where(delta > 0, 0)).ewm(alpha=1/self.rsi_period, adjust=False).mean()
        loss = (-delta.where(delta < 0, 0)).ewm(alpha=1/self.rsi_period, adjust=False).mean()
        rs = gain / loss
        df['RSI'] = 100 - (100 / (1 + rs))

        buy_signal = df['RSI'] < self.buy_thresh
        sell_signal = df['RSI'] > self.sell_thresh

        df['signal'] = np.where(buy_signal, 1, np.where(sell_signal, -1, np.nan))
        df['signal'] = df['signal'].ffill().fillna(-1)

        raw_signal = df['signal'] == 1
        shifted = raw_signal.shift(1)
        df['in_market'] = np.where(shifted.isna(), False, shifted).astype(bool)
        return df


class Backtester:
    """The simulation engine handling money, drawdowns, and data ingestion."""
    def __init__(self, base_ticker="^NDX", start_date="1999-01-01", period_years=25,
                 leverage=3, expense_ratio=0.0095, initial_fund=10000, annual_dca=0,
                 monthly_dca=0, apply_tax=False, verbose=True, signal_ticker=None):
        self.base_ticker   = base_ticker
        # signal_ticker: ticker used to generate strategy signals (in_market).
        # If None or same as base_ticker, standard single-ticker mode.
        # If different (e.g. base="^NDX", signal="^GSPC"), the strategy reads
        # ^GSPC price/indicators for signal generation but portfolio returns
        # are computed from ^NDX daily moves — i.e. "trade TQQQ on SP500 signal".
        self.signal_ticker = signal_ticker if signal_ticker else base_ticker
        self.start_dt      = pd.to_datetime(start_date)
        self.end_dt        = self.start_dt + pd.DateOffset(years=period_years)
        self.period_years  = period_years
        self.leverage      = leverage
        self.expense_ratio = expense_ratio
        self.initial_fund  = initial_fund
        self.annual_dca    = annual_dca
        self.monthly_dca   = monthly_dca
        self.apply_tax     = apply_tax
        self.verbose       = verbose

    def run(self, strategy):
        """Executes the provided strategy and returns the results."""
        # 1. Generate signals on the signal ticker (full history for warm-up)
        df = get_cached_signals(self.signal_ticker)
        df, strat_stats = strategy.generate_signals(df)

        # 2. Cross-signal mode: overlay return columns from the tradeable ticker.
        #    in_market stays from signal_ticker; Daily_Return_1x / Open2Close /
        #    Overnight_Return are replaced with base_ticker's actual daily moves.
        if self.signal_ticker != self.base_ticker:
            df_ret = get_cached_signals(self.base_ticker)
            for col in ['Daily_Return_1x', 'Open2Close', 'Overnight_Return']:
                df[col] = df_ret[col]
            # Drop dates where the return ticker has no data (e.g. different
            # listing history between ^GSPC and ^NDX)
            df = df.dropna(subset=['Daily_Return_1x'])

        # 3. Slice for the test period AFTER signals are generated on full history
        df = df[(df.index >= self.start_dt) & (df.index <= self.end_dt)]
        if df.empty:
            return None

        # Reject windows where real data doesn't cover the full requested
        # period (e.g. nominal start_date predates the ticker's actual
        # history). Without this, a window silently truncates instead of
        # being rejected, corrupting rolling-window statistics with
        # shorter, non-comparable periods mixed in as if they were full.
        actual_span_days = (df.index.max() - df.index.min()).days
        requested_span_days = (self.end_dt - self.start_dt).days
        if actual_span_days < requested_span_days * 0.98:
            return None

        # 4. Run the math engine
        results = self._run_portfolio_math(df)

        # 5. Calculate universal trade stats directly from the DataFrame
        trade_stats = self._calculate_trade_stats(df)

        # 6. Combine all results and print
        final_results = {**results, **trade_stats, **strat_stats, "strategy": strategy.name}

        if self.verbose:
            self._print_results(final_results)

        return final_results

    def _calculate_trade_stats(self, df):
        """Calculates trades and cash duration strictly from the in_market column."""
        # Calculate total trades (flips from False to True)
        trades = (df['in_market'] & ~df['in_market'].shift(1, fill_value=False)).sum()

        # Calculate cash periods and durations
        is_cash = ~df['in_market']
        blocks = is_cash.ne(is_cash.shift()).cumsum()
        cash_durations = blocks[is_cash].value_counts()

        total_cash_periods = len(cash_durations)
        avg_cash_hold = cash_durations.mean() if not cash_durations.empty else 0.0

        # Rebalances: days the position changes leverage without going to cash
        # (only meaningful for a variable-exposure sleeve).
        rebalances = 0
        if 'target_leverage' in df.columns:
            lev = df['target_leverage'].values.astype(float)
            prev = np.empty(len(lev)); prev[0] = 0.0; prev[1:] = lev[:-1]
            rebalances = int(np.sum((lev > 0) & (prev > 0) & (lev != prev)))

        # Average leverage over in-market days (only meaningful for a
        # variable-exposure sleeve). NaN when there is no leverage column.
        avg_leverage = float("nan")
        if 'target_leverage' in df.columns:
            lev = df['target_leverage'].values.astype(float)
            in_mkt_lev = lev[lev > 0]
            avg_leverage = float(in_mkt_lev.mean()) if in_mkt_lev.size else 0.0

        return {
            "total_trades": int(trades),
            "avg_cash_hold": float(avg_cash_hold),
            "total_cash_periods": int(total_cash_periods),
            "rebalances": rebalances,
            "avg_leverage": avg_leverage
        }

    def _run_portfolio_math(self, df):
        """
        Core accounting math for TWR, leverage drag, and drawdowns.

        Execution model (next-day open):
        - ENTRY day  (in_market flips False→True): enters at today's open,
          earns Open2Close return at leverage.
        - HOLD days  (in_market stays True):  earns full close-to-close return.
        - EXIT day   (in_market flips True→False): sells at today's open,
          captures overnight gap at leverage; then tax is applied (if enabled).
        - CASH days  (in_market stays False): earns money-market rate (BR×0.8).

        Tax model (when apply_tax=True):
        - On each exit, realised gain = portfolio_value_after_exit - cost_basis
        - Hold duration determines rate: TAX_LONG_TERM_RATE (>365d) or
          TAX_SHORT_TERM_RATE (<=365d).  Only positive gains are taxed.
        - Tax drag is reflected in both final_value AND twr_index (after-tax TWR).

        Performance: all daily returns are pre-vectorised into a NumPy array
        before the loop. The scalar loop only handles state that depends on the
        running portfolio value: DCA injections, tax deductions, drawdown.
        """
        # --- Pre-extract columns to NumPy (eliminates per-row attribute lookups) ---
        n         = len(df)
        dates     = df.index
        in_mkt    = df['in_market'].values.astype(bool)
        br_arr    = df['BR'].values.astype(float)
        ret_arr   = np.nan_to_num(df['Daily_Return_1x'].values.astype(float))
        o2c_arr   = np.nan_to_num(df['Open2Close'].values.astype(float))
        ovn_arr   = np.nan_to_num(df['Overnight_Return'].values.astype(float))
        years_arr = dates.year
        # Unique integer key per calendar month (…, 24000+1=Jan, +2=Feb, …),
        # so a strictly increasing value marks the first trading day of a new
        # month — the trigger for a monthly DCA injection.
        month_key_arr = np.asarray(dates.year) * 12 + np.asarray(dates.month)

        # --- Per-day target leverage ---
        # A strategy may emit a `target_leverage` column (0..3) for a variable-
        # exposure sleeve. Absent, fall back to the scalar `self.leverage` gated
        # by in_market — bit-for-bit identical to the pre-vector behavior.
        if 'target_leverage' in df.columns:
            new_L = np.nan_to_num(df['target_leverage'].values.astype(float))
        else:
            new_L = np.where(in_mkt, float(self.leverage), 0.0)
        old_L      = np.empty(n, dtype=float)
        old_L[0]   = 0.0
        old_L[1:]  = new_L[:-1]

        in_now  = new_L > 0
        in_prev = old_L > 0
        entering_mask = in_now & ~in_prev                    # cash -> position
        exiting_mask  = ~in_now & in_prev                    # position -> cash
        gear_change   = in_now & in_prev & (new_L != old_L)  # rebalance, stay invested

        # --- Pre-compute the full daily_return array in one vectorised pass ---
        drag_new = (((new_L - 1) * br_arr) + self.expense_ratio) / 252
        drag_old = (((old_L - 1) * br_arr) + self.expense_ratio) / 252
        cash_ret = (br_arr * 0.8) / 252

        # Hold default: leveraged close-to-close when in market, cash when out.
        daily_ret_arr = np.where(in_now, ret_arr * new_L - drag_new, cash_ret)
        # Entry days: entered at open, only earn open->close at the new exposure.
        daily_ret_arr[entering_mask] = (o2c_arr[entering_mask] * new_L[entering_mask]
                                        - drag_new[entering_mask])
        # Exit days: sold at open, only the overnight gap at the OLD exposure.
        daily_ret_arr[exiting_mask]  = (ovn_arr[exiting_mask] * old_L[exiting_mask]
                                        - drag_old[exiting_mask])
        # Gear-change days: overnight gap at old exposure, intraday at new (a
        # next-day-open rebalance). Reduces to entry/exit when one side is 0.
        daily_ret_arr[gear_change]   = (ovn_arr[gear_change] * old_L[gear_change]
                                        + o2c_arr[gear_change] * new_L[gear_change]
                                        - drag_new[gear_change])

        # --- Scalar loop: only handles running-value-dependent state ---
        portfolio_value = self.initial_fund
        total_principal = self.initial_fund
        current_year      = int(years_arr[0])
        current_month_key = int(month_key_arr[0])
        peak_value      = self.initial_fund
        min_value       = self.initial_fund
        max_drawdown    = 0.0
        twr_index       = 1.0

        total_tax_paid = 0.0
        trade_log      = []
        entry_idx      = -1       # array index of last entry (-1 = no open position)
        cost_basis_val = 0.0
        portfolio_values = np.empty(n)  # daily equity curve, for drawdown-episode analysis

        for i in range(n):
            # Capture cost basis BEFORE applying today's return (entry day only)
            if entering_mask[i]:
                entry_idx      = i
                cost_basis_val = portfolio_value

            # Apply pre-computed return (fast: array read + multiply, no branches)
            dr              = daily_ret_arr[i]
            portfolio_value *= (1 + dr)
            twr_index       *= (1 + dr)

            # Tax + trade log on exit (fires ~once per trade, not every row)
            if exiting_mask[i] and entry_idx >= 0:
                hold_days     = (dates[i] - dates[entry_idx]).days
                gross_ret_pct = (portfolio_value - cost_basis_val) / cost_basis_val * 100
                trade_record  = {
                    "entry_date"    : dates[entry_idx],
                    "exit_date"     : dates[i],
                    "hold_days"     : hold_days,
                    "gross_ret_pct" : gross_ret_pct,
                    "tax_paid"      : 0.0,
                    "tax_type"      : "",
                }
                if self.apply_tax:
                    gain = portfolio_value - cost_basis_val
                    if gain > 0:
                        rate     = TAX_LONG_TERM_RATE if hold_days > 365 else TAX_SHORT_TERM_RATE
                        tax      = gain * rate
                        total_tax_paid  += tax
                        portfolio_value -= tax
                        twr_index       *= portfolio_value / (portfolio_value + tax)
                        trade_record["tax_paid"] = tax
                        trade_record["tax_type"] = "Long-term" if hold_days > 365 else "Short-term"
                trade_log.append(trade_record)
                entry_idx = -1

            # DCA: inject cash once per year (fires ~once per year, not every row)
            if self.annual_dca > 0 and years_arr[i] > current_year:
                current_year    = int(years_arr[i])
                total_principal += self.annual_dca
                portfolio_value += self.annual_dca
                # If we're mid-position, the fresh cash becomes part of this
                # position's basis — otherwise it would be taxed as gain on the
                # eventual exit. (No-op when in cash: basis is re-captured at the
                # next entry, which already includes this cash.)
                if entry_idx >= 0:
                    cost_basis_val += self.annual_dca

            # Monthly DCA: inject once per calendar month, on the first trading
            # day of each new month. New cash joins portfolio_value, so it earns
            # whatever the strategy is doing that day — the money-market rate
            # while in cash, the leveraged position while in-market — exactly
            # like the initial fund. First (partial) month gets no injection.
            if self.monthly_dca > 0 and month_key_arr[i] > current_month_key:
                current_month_key = int(month_key_arr[i])
                total_principal  += self.monthly_dca
                portfolio_value  += self.monthly_dca
                # Mid-position contributions add to basis (see annual block).
                if entry_idx >= 0:
                    cost_basis_val += self.monthly_dca

            # Drawdown tracking
            if portfolio_value > peak_value: peak_value = portfolio_value
            if portfolio_value < min_value:  min_value  = portfolio_value
            drawdown = (portfolio_value - peak_value) / peak_value
            if drawdown < max_drawdown: max_drawdown = drawdown

            portfolio_values[i] = portfolio_value

        result = {
            "final_value"    : portfolio_value,
            "total_invested" : total_principal,
            "max_drawdown"   : max_drawdown * 100,
            # Alternative drawdown metric: worst equity relative to the INITIAL
            # fund (how far below the money originally put in the account ever
            # fell), vs max_drawdown's running-peak-to-trough. <= 0 always; 0
            # means the account never dipped below its starting capital.
            # min_value is initialised to initial_fund and only ratchets down,
            # so this is exactly min(0, lowest_equity/initial - 1). Meaningful
            # for lump-sum runs (annual_dca=0); with DCA the initial fund is
            # only the first contribution, so read it accordingly.
            "max_dd_vs_initial": (min_value / self.initial_fund - 1) * 100,
            # Use actual trading days for annualisation — more accurate than
            # configured period_years when data has gaps or partial years.
            "strategy_twr"   : ((twr_index ** (252 / len(df))) - 1) * 100,
            "total_roi"      : ((portfolio_value - total_principal) / total_principal) * 100,
            "min_value"      : min_value,
            "trade_log"      : trade_log,
            # Daily equity curve, for drawdown-episode analysis (peak-to-trough
            # periods) that the single max_drawdown scalar above can't show.
            "equity_curve"   : pd.Series(portfolio_values, index=dates),
        }
        if self.apply_tax:
            result["total_tax_paid"] = total_tax_paid
        return result


    def _print_results(self, res):
        tax_str  = " | Tax-Aware (After-Tax TWR)" if self.apply_tax else ""
        if self.monthly_dca > 0:
            mode_str = f" | DCA: ${self.monthly_dca:,.0f}/mo"
        elif self.annual_dca > 0:
            mode_str = f" | DCA: ${self.annual_dca:,.0f}/yr"
        else:
            mode_str = " | Lump Sum"
        print(f"--- Running {res['strategy']}: {self.leverage}x {self.base_ticker}{mode_str}{tax_str} ---")

        if self.annual_dca > 0 or self.monthly_dca > 0:
            print(f"Total Invested: ${res['total_invested']:,.2f}")
            print(f"Total ROI:      {res['total_roi']:,.2f}%")

        print(f"Final Value:    ${res['final_value']:,.2f}")
        print(f"Lowest Value:   ${res['min_value']:,.2f}")
        print(f"Strategy TWR:   {res['strategy_twr']:,.2f}%" +
              (" (after-tax)" if self.apply_tax else ""))
        print(f"Max Drawdown:   {res['max_drawdown']:.4f}%")

        if self.apply_tax and "total_tax_paid" in res:
            print(f"Tax Paid:       ${res['total_tax_paid']:,.2f}")

        # Print the new universal stats
        print(f"Total Trades:   {res.get('total_trades', 0)}")
        print(f"Avg Cash Hold:  {res.get('avg_cash_hold', 0):.1f} Trading Days | Total Cash Periods: {res.get('total_cash_periods', 0)}")

        # --- Per-trade log ---
        trade_log = res.get("trade_log", [])
        if trade_log:
            print(f"\n  {'#':<4} {'Entry':<12} {'Exit':<12} {'Hold Days':<11} {'Return':>8}  {'Tax Info'}")
            print(f"  {'-'*4} {'-'*11} {'-'*11} {'-'*10} {'-'*8}  {'-'*26}")
            for i, t in enumerate(trade_log, 1):
                tax_info = ""
                if self.apply_tax and t.get("tax_paid", 0) > 0:
                    tax_info = f"{t['tax_type']}, Tax: ${t['tax_paid']:,.0f}"
                print(f"  {i:<4} {str(t['entry_date'])[:10]:<12} {str(t['exit_date'])[:10]:<12} "
                      f"{t['hold_days']:<11} {t['gross_ret_pct']:>+7.1f}%  {tax_info}")

        # Print any remaining custom stats returned by the strategy
        skip_keys = {"strategy", "final_value", "total_invested", "max_drawdown", "strategy_twr",
                     "total_roi", "min_value", "total_trades", "avg_cash_hold", "total_cash_periods",
                     "total_tax_paid", "trade_log"}
        for key, value in res.items():
            if key in skip_keys:
                continue
            formatted_key = key.replace("_", " ").title()
            print(f"{formatted_key}:{' ' * (14 - len(formatted_key))}{value}")
        print("\n")

class RollingBacktester:
    """Orchestrates multiple backtests across a rolling window of start dates."""
    def __init__(self, start_dates, base_ticker="^NDX", period_years=25,
                 leverage=3, expense_ratio=0.0095, initial_fund=10000, annual_dca=0,
                 monthly_dca=0, apply_tax=False, metric_key="strategy_twr",
                 metric_label="TWR", signal_ticker=None):
        self.start_dates   = start_dates
        self.base_ticker   = base_ticker
        self.signal_ticker = signal_ticker if signal_ticker else base_ticker
        self.period_years  = period_years
        self.leverage      = leverage
        self.expense_ratio = expense_ratio
        self.initial_fund  = initial_fund
        self.annual_dca    = annual_dca
        self.monthly_dca   = monthly_dca
        self.apply_tax     = apply_tax
        self.metric_key    = metric_key
        self.metric_label  = metric_label

    def run(self, strategies):
        """
        Executes a list of Strategy objects across all start dates in parallel.
        Returns a formatted DataFrame comparing them.

        Thread safety: both caches are pre-warmed before launching threads so
        all workers only read (no concurrent downloads). Each Backtester and
        each strategy call operates on its own data copy.
        """
        metric_key   = self.metric_key
        metric_label = self.metric_label

        # Pre-warm both caches before parallel workers start
        get_cached_signals(self.signal_ticker)
        if self.signal_ticker != self.base_ticker:
            get_cached_signals(self.base_ticker)

        def _run_single(start_date):
            date_str = start_date.strftime('%Y-%m-%d')
            env = Backtester(
                base_ticker   = self.base_ticker,
                signal_ticker = self.signal_ticker,
                start_date    = date_str,
                period_years  = self.period_years,
                leverage      = self.leverage,
                expense_ratio = self.expense_ratio,
                initial_fund  = self.initial_fund,
                annual_dca    = self.annual_dca,
                monthly_dca   = self.monthly_dca,
                apply_tax     = self.apply_tax,
                verbose       = False,
            )
            row_data = {"Start Date": start_date}
            for strat in strategies:
                res = env.run(strat)
                if res is None:
                    return None  # Missing data — skip this date
                row_data[f"{strat.name} {metric_label} (%)"] = res[metric_key]
                row_data[f"{strat.name} Max DD (%)"]          = res["max_drawdown"]
                row_data[f"{strat.name} Max DD vs Initial (%)"] = res.get("max_dd_vs_initial", 0.0)
                row_data[f"{strat.name} Total Trades"]        = res.get("total_trades", 0)
                # Money-weighted dollar outcomes — the metrics DCA actually
                # moves (TWR above is cash-flow-invariant). Present for every
                # run; only meaningful to read when contributing.
                row_data[f"{strat.name} Final Value"]    = res.get("final_value", 0.0)
                row_data[f"{strat.name} Total Invested"] = res.get("total_invested", 0.0)
                row_data[f"{strat.name} Total ROI (%)"]  = res.get("total_roi", 0.0)
            return row_data

        workers = min(8, len(self.start_dates))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures      = [pool.submit(_run_single, d) for d in self.start_dates]
            raw          = [f.result() for f in futures]
            results_list = [r for r in raw if r is not None]

        return pd.DataFrame(results_list)


def run_experiment_suite(
    configs,
    strategies,
    start_dates,
    period_years=26,
    annual_dca=0,
    monthly_dca=0,
    base_ticker="^NDX",
    signal_ticker=None,
    initial_fund=10000,
    apply_tax=False,
    print_summary=True
):
    """
    Takes a list of leverage configs and strategies, runs them all through
    the RollingBacktester, and optionally prints a statistical summary.
    Returns a dictionary mapping config names to their result DataFrames.
    """
    all_rolling_results = {}

    # 1. Execution Loop
    for config in configs:
        if print_summary:
            print(f"🚀 RUNNING MONTHLY ROLLING BACKTEST: {config['name']}...")

        orchestrator = RollingBacktester(
            start_dates=start_dates,
            base_ticker=base_ticker,
            signal_ticker=signal_ticker,
            period_years=period_years,
            leverage=config['leverage'],
            expense_ratio=config['expense'],
            initial_fund=initial_fund,
            annual_dca=annual_dca,
            monthly_dca=monthly_dca,
            apply_tax=apply_tax
        )

        df_result = orchestrator.run(strategies)
        all_rolling_results[config['name']] = df_result

    # 2. Summary Printing
    if print_summary:
        metric_label = "TWR"
        print(f"\n{'='*75}\n📊 SUMMARY STATISTICS ({metric_label} & Drawdowns)\n{'='*75}")

        for config_name, df_res in all_rolling_results.items():
            if df_res.empty:
                print(f"--- {config_name} ---\nNo valid data.\n")
                continue

            print(f"--- {config_name} ---")
            for strat in strategies:
                # Define column headers dynamically
                ret_col = f"{strat.name} {metric_label} (%)"
                dd_col = f"{strat.name} Max DD (%)"
                trades_col = f"{strat.name} Total Trades"

                if ret_col in df_res.columns and dd_col in df_res.columns:
                    avg_val = df_res[ret_col].mean()
                    med_val = df_res[ret_col].median()

                    # Calculate average trades per period
                    avg_trades = df_res[trades_col].mean() if trades_col in df_res.columns else 0

                    worst_ret_idx = df_res[ret_col].idxmin()
                    worst_dd_idx = df_res[dd_col].idxmin()

                    worst_val = df_res.loc[worst_ret_idx, ret_col]
                    worst_dd = df_res.loc[worst_dd_idx, dd_col]

                    worst_ret_date = str(df_res.loc[worst_ret_idx, 'Start Date'])[:10]
                    worst_dd_date = str(df_res.loc[worst_dd_idx, 'Start Date'])[:10]

                    print(f"[{strat.name}]")
                    print(f"  {metric_label:<9} -> Avg: {avg_val:>8.2f}% | Med: {med_val:>8.2f}%")
                    print(f"               Worst: {worst_val:>8.2f}% (Started: {worst_ret_date})")
                    print(f"  Max DD:   {worst_dd:>8.2f}% (Started: {worst_dd_date})")
                    print(f"  Trades:   Avg {avg_trades:.1f} per period\n")

    return all_rolling_results


def warmup_aware_start_dates(tickers, period_years):
    """Generate monthly rolling-window start dates, warmup-aware per ticker.

    The earliest usable start date is the latest of the given tickers'
    real data start dates, plus a 210-calendar-day offset (~200 trading
    days) so the 200-day SMA/EMA indicators are fully warmed up before
    the window begins. `tickers` should include every ticker actually
    used by the backtest (both base and signal ticker for cross-signal
    setups) since the window can't start until *all* of them have data.
    """
    warmup_start = max(get_cached_data(t).index[0] for t in tickers) + pd.DateOffset(days=210)
    end_date = pd.Timestamp.today() - pd.DateOffset(years=period_years)
    return pd.date_range(start=warmup_start, end=end_date, freq=pd.DateOffset(months=1))


def summarize_rolling_results(df_res, strategies, metric_label="TWR"):
    """Summarizes a RollingBacktester result DataFrame into per-strategy stats."""
    rows = []
    for strat in strategies:
        ret_col = f"{strat.name} {metric_label} (%)"
        dd_col = f"{strat.name} Max DD (%)"
        ddvi_col = f"{strat.name} Max DD vs Initial (%)"
        trades_col = f"{strat.name} Total Trades"
        if ret_col not in df_res.columns:
            continue
        rows.append({
            "Strategy": strat.name,
            "Avg TWR": df_res[ret_col].mean(),
            "Med TWR": df_res[ret_col].median(),
            "Worst TWR": df_res[ret_col].min(),
            # Worst DD must be the deepest drawdown observed across ALL windows
            # for this strategy — independent of which window had the worst
            # TWR. Matches this same file's print-summary convention above.
            "Worst DD": df_res[dd_col].min(),
            # Worst DD vs Initial: deepest dip below the starting capital across
            # all windows (0 if no window ever went below initial). Absent from
            # older result frames, so default gracefully.
            "Worst DD vs Initial": df_res[ddvi_col].min() if ddvi_col in df_res.columns else float("nan"),
            "Avg Trades": df_res[trades_col].mean(),
        })
    return rows
