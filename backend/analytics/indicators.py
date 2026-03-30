"""
analytics/indicators.py
───────────────────────
Pure, stateless technical indicator functions.

Design principles
─────────────────
• Pure functions: same input → same output, zero side effects (deterministic).
• NumPy / pandas only — no external TA libraries to avoid versioning issues.
• All functions accept a pandas DataFrame with columns:
  ['timestamp', 'open', 'high', 'low', 'close', 'volume']
• Return Series or scalar float — never mutate the input DataFrame.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


# ─── Trend indicators ────────────────────────────────────────────────────────

def ema(series: pd.Series, period: int) -> pd.Series:
    """
    Exponential Moving Average.

    Uses pandas ewm with span= interpretation so that:
      alpha = 2 / (period + 1)
    which is the standard EMA definition used in trading.
    """
    return series.ewm(span=period, adjust=False).mean()


def ema_slope(series: pd.Series, period: int, lookback: int = 5) -> pd.Series:
    """
    Linear slope of the EMA over the last `lookback` bars.

    A positive slope confirms upward trend momentum.
    Normalised by the EMA value so the slope is comparable across assets.
    """
    e = ema(series, period)
    slope = (e - e.shift(lookback)) / lookback / e
    return slope


def adx(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """
    Average Directional Index (Wilder's method).

    ADX > 25 → trending market.
    ADX < 20 → ranging / sideways market.
    """
    high = df["high"]
    low = df["low"]
    close = df["close"]

    # True Range
    tr = pd.concat(
        [
            high - low,
            (high - close.shift(1)).abs(),
            (low - close.shift(1)).abs(),
        ],
        axis=1,
    ).max(axis=1)

    # Directional Movement
    up_move = high.diff()
    down_move = -low.diff()

    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    atr_w = tr.ewm(alpha=1 / period, adjust=False).mean()
    plus_di = 100 * pd.Series(plus_dm, index=df.index).ewm(alpha=1 / period, adjust=False).mean() / atr_w
    minus_di = 100 * pd.Series(minus_dm, index=df.index).ewm(alpha=1 / period, adjust=False).mean() / atr_w

    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di + 1e-9)
    adx_val = dx.ewm(alpha=1 / period, adjust=False).mean()
    return adx_val


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """
    Average True Range.

    Measures market volatility.  Used for:
    • SL distance calculation
    • Volatility normalisation
    • Regime expansion detection
    """
    high = df["high"]
    low = df["low"]
    close = df["close"]

    tr = pd.concat(
        [
            high - low,
            (high - close.shift(1)).abs(),
            (low - close.shift(1)).abs(),
        ],
        axis=1,
    ).max(axis=1)

    return tr.ewm(span=period, adjust=False).mean()


# ─── Price structure ──────────────────────────────────────────────────────────

def swing_highs(df: pd.DataFrame, lookaround: int = 3) -> pd.Series:
    """
    Identify swing highs: a bar where 'high' is the highest in
    [i-lookaround, i+lookaround] window.

    Returns a boolean Series (True = swing high).
    """
    highs = df["high"]
    is_high = highs == highs.rolling(2 * lookaround + 1, center=True).max()
    return is_high.fillna(False)


def swing_lows(df: pd.DataFrame, lookaround: int = 3) -> pd.Series:
    """
    Identify swing lows: a bar where 'low' is the lowest in window.

    Returns a boolean Series (True = swing low).
    """
    lows = df["low"]
    is_low = lows == lows.rolling(2 * lookaround + 1, center=True).min()
    return is_low.fillna(False)


def hh_hl_structure(df: pd.DataFrame, window: int = 20) -> bool:
    """
    Detect Higher High / Higher Low structure (uptrend) in last `window` bars.

    Uptrend criterion:
    • Last confirmed swing high > previous swing high (HH)
    • Last confirmed swing low > previous swing low (HL)

    Returns True if HH+HL detected (bullish structure).
    """
    recent = df.iloc[-window:].copy()
    sh = swing_highs(recent)
    sl = swing_lows(recent)

    sh_prices = recent.loc[sh, "high"].values
    sl_prices = recent.loc[sl, "low"].values

    if len(sh_prices) >= 2 and len(sl_prices) >= 2:
        return bool(sh_prices[-1] > sh_prices[-2] and sl_prices[-1] > sl_prices[-2])
    return False


def lh_ll_structure(df: pd.DataFrame, window: int = 20) -> bool:
    """
    Detect Lower High / Lower Low structure (downtrend) in last `window` bars.

    Returns True if LH+LL detected (bearish structure).
    """
    recent = df.iloc[-window:].copy()
    sh = swing_highs(recent)
    sl = swing_lows(recent)

    sh_prices = recent.loc[sh, "high"].values
    sl_prices = recent.loc[sl, "low"].values

    if len(sh_prices) >= 2 and len(sl_prices) >= 2:
        return bool(sh_prices[-1] < sh_prices[-2] and sl_prices[-1] < sl_prices[-2])
    return False


# ─── Range detection ──────────────────────────────────────────────────────────

def horizontal_compression_ratio(df: pd.DataFrame, window: int = 20) -> float:
    """
    Measure how compressed price is compared to its own ATR.

    Ratio = (High - Low of window) / mean(ATR of window)

    A low ratio (< 2.0) indicates a tight, ranging market.
    """
    recent = df.iloc[-window:]
    price_range = recent["high"].max() - recent["low"].min()
    mean_atr = atr(df, period=14).iloc[-window:].mean()

    if mean_atr == 0:
        return float("inf")  # Something is wrong; treat as not ranging

    return float(price_range / mean_atr)


def to_dataframe(ohlcv: list[list]) -> pd.DataFrame:
    """
    Convert raw CCXT OHLCV list to a typed DataFrame.

    Input:  [[timestamp, open, high, low, close, volume], ...]
    Output: DataFrame with proper dtypes and a DatetimeIndex.
    """
    df = pd.DataFrame(
        ohlcv, columns=["timestamp", "open", "high", "low", "close", "volume"]
    )
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df = df.set_index("timestamp")
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)
    return df
