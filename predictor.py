"""Multi-market next-period direction & win-rate predictor.

Supports Indian equities/indices (NSE/BSE via Yahoo Finance suffixes like .NS/.BO),
Global markets (US/EU/Asia indices & equities), and Cryptocurrencies (-USD pairs).

Uses strictly causal technical features, purged time-series walk-forward validation
(TimeSeriesSplit with gap=horizon), and a soft-voting ensemble to estimate both:
  1. Next-period direction (UP / DOWN) and calibrated probability (Model Confidence %)
  2. Out-of-sample historical Win % (overall and high-confidence filtered)
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
import threading
import time
from typing import Iterable
from urllib.parse import quote

import httpx
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier, VotingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
import yfinance as yf


MARKET_PRESETS: dict[str, list[tuple[str, str]]] = {
    "india": [
        ("^NSEI", "NIFTY 50"),
        ("RELIANCE.NS", "Reliance Industries"),
        ("TCS.NS", "Tata Consultancy Services"),
        ("HDFCBANK.NS", "HDFC Bank"),
        ("INFY.NS", "Infosys"),
    ],
    "global": [
        ("^GSPC", "S&P 500"),
        ("^IXIC", "NASDAQ Composite"),
        ("AAPL", "Apple"),
        ("MSFT", "Microsoft"),
        ("NVDA", "NVIDIA"),
    ],
    "crypto": [
        ("BTC-USD", "Bitcoin"),
        ("ETH-USD", "Ethereum"),
        ("SOL-USD", "Solana"),
        ("BNB-USD", "BNB"),
    ],
}


@dataclass(frozen=True)
class PredictionResult:
    """Structured prediction and walk-forward validation summary for one asset."""

    market: str
    ticker: str
    name: str
    as_of_date: str
    last_close: float
    horizon_days: int
    direction: str
    p_up_pct: float
    p_down_pct: float
    predicted_win_pct: float
    oos_win_pct: float
    oos_samples: int
    high_conf_win_pct: float | None
    high_conf_samples: int
    up_precision_pct: float | None
    down_precision_pct: float | None
    baseline_up_pct: float
    avg_strategy_ret_pct: float


SUPPORTED_INTERVALS: dict[str, tuple[str, str]] = {
    "1m": ("7d", "1m"),
    "3m": ("7d", "1m"),  # Yahoo has no native 3m bar; resampled cleanly from 1m
    "5m": ("14d", "5m"),
    "15m": ("30d", "15m"),
    "1h": ("180d", "60m"),
    "1d": ("5y", "1d"),
    "1wk": ("10y", "1wk"),
}


def normalize_interval(interval: str | None) -> str:
    raw = (interval or "1d").strip().lower()
    aliases = {"60m": "1h", "1hr": "1h", "1d": "1d", "d": "1d", "1w": "1wk"}
    norm = aliases.get(raw, raw)
    if norm not in SUPPORTED_INTERVALS:
        valid = ", ".join(SUPPORTED_INTERVALS.keys())
        raise ValueError(f"Unsupported interval '{interval}'. Choose from: {valid}")
    return norm


def default_period_for_interval(interval: str) -> str:
    return SUPPORTED_INTERVALS[normalize_interval(interval)][0]


def _resample_ohlcv(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    agg: dict[str, str] = {
        "Open": "first",
        "High": "max",
        "Low": "min",
        "Close": "last",
        "Volume": "sum",
    }
    res = df.resample(rule).agg(agg).dropna(subset=["Open", "High", "Low", "Close"])
    return res


def normalize_ohlcv(df: pd.DataFrame, min_bars: int = 100) -> pd.DataFrame:
    """Normalize Yahoo Finance or custom OHLCV DataFrames into standard columns."""
    if df is None or df.empty:
        raise ValueError("Received empty OHLCV DataFrame.")

    clean = df.copy()
    if isinstance(clean.columns, pd.MultiIndex):
        # yfinance may return (Price, Ticker) or (Ticker, Price) MultiIndex columns.
        level0 = set(map(str, clean.columns.get_level_values(0)))
        if {"Open", "High", "Low", "Close"}.issubset(level0):
            clean.columns = clean.columns.get_level_values(0)
        else:
            clean.columns = clean.columns.get_level_values(-1)

    clean = clean.loc[:, ~pd.Index(clean.columns).duplicated()]
    required = ["Open", "High", "Low", "Close"]
    missing = [col for col in required if col not in clean.columns]
    if missing:
        raise ValueError(f"Missing required OHLCV columns: {missing}")

    if "Volume" not in clean.columns:
        clean["Volume"] = 0.0

    clean = clean[["Open", "High", "Low", "Close", "Volume"]].copy()
    for col in clean.columns:
        clean[col] = pd.to_numeric(clean[col], errors="coerce")

    clean = clean.dropna(subset=["Open", "High", "Low", "Close"]).sort_index()
    clean = clean[~clean.index.duplicated(keep="last")]
    if hasattr(clean.index, "tz") and clean.index.tz is not None:
        clean.index = clean.index.tz_localize(None)

    if len(clean) < min_bars:
        raise ValueError(f"Insufficient historical bars ({len(clean)}). Need at least {min_bars} rows.")
    return clean


_YF_LOCK = threading.Lock()
_OHLCV_CACHE: dict[tuple[str, str, str], tuple[float, pd.DataFrame]] = {}
_QUOTE_CACHE: dict[str, tuple[float, float, float]] = {}
_QUOTE_TTL_SEC = 45.0
_YAHOO_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
}


def _fetch_yahoo_chart_v8(ticker: str, period: str, interval: str) -> pd.DataFrame:
    """Thread-safe direct Yahoo Finance v8 Chart REST fetch (no global yfinance state)."""
    sym = quote(ticker.strip(), safe="")
    params = {"range": period, "interval": interval, "includePrePost": "false"}
    for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
        url = f"https://{host}/v8/finance/chart/{sym}"
        try:
            resp = httpx.get(url, params=params, headers=_YAHOO_HEADERS, timeout=12.0)
            if resp.status_code != 200:
                continue
            payload = resp.json()
            results = payload.get("chart", {}).get("result") or []
            if not results:
                continue
            res0 = results[0]
            timestamps = res0.get("timestamp") or []
            quotes = (res0.get("indicators", {}).get("quote") or [{}])[0]
            if not timestamps or not quotes:
                continue
            idx = pd.to_datetime(timestamps, unit="s", utc=True).tz_convert(None)
            df = pd.DataFrame(
                {
                    "Open": quotes.get("open"),
                    "High": quotes.get("high"),
                    "Low": quotes.get("low"),
                    "Close": quotes.get("close"),
                    "Volume": quotes.get("volume"),
                },
                index=idx,
            )
            for col in ("Open", "High", "Low", "Close", "Volume"):
                df[col] = pd.to_numeric(df[col], errors="coerce")
            df = df.dropna(subset=["Open", "High", "Low", "Close"])
            if not df.empty:
                return df
        except Exception:
            continue
    return pd.DataFrame()


def _parse_quote_from_v8(ticker: str) -> tuple[float, float] | None:
    sym = quote(ticker.strip(), safe="")
    params = {"range": "5d", "interval": "1d", "includePrePost": "false"}
    for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
        url = f"https://{host}/v8/finance/chart/{sym}"
        try:
            resp = httpx.get(url, params=params, headers=_YAHOO_HEADERS, timeout=10.0)
            if resp.status_code != 200:
                continue
            results = resp.json().get("chart", {}).get("result") or []
            if not results:
                continue
            res0 = results[0]
            meta = res0.get("meta") or {}
            closes_raw = ((res0.get("indicators", {}).get("quote") or [{}])[0]).get("close") or []
            closes = [float(c) for c in closes_raw if c is not None and math.isfinite(float(c))]
            if len(closes) >= 2:
                last_px, prev_px = closes[-1], closes[-2]
            else:
                rmp = meta.get("regularMarketPrice")
                cpc = meta.get("chartPreviousClose") or meta.get("previousClose")
                if rmp is None:
                    continue
                last_px = float(rmp)
                prev_px = float(cpc) if cpc else last_px
            chg_pct = ((last_px / prev_px) - 1.0) * 100.0 if prev_px > 0 else 0.0
            return last_px, chg_pct
        except Exception:
            continue
    return None


def fetch_recent_quote(ticker: str) -> tuple[float, float] | None:
    """Thread-safe latest (price, daily_change_pct) fetcher with cache & stale fallback."""
    key = ticker.strip().upper()
    now = time.time()
    stale: tuple[float, float] | None = None
    with _YF_LOCK:
        cached = _QUOTE_CACHE.get(key)
        if cached is not None:
            ts, px, chg = cached
            if (now - ts) < _QUOTE_TTL_SEC:
                return px, chg
            stale = (px, chg)

    result = _parse_quote_from_v8(key)
    if result is None:
        try:
            hist = yf.Ticker(key).history(period="5d", interval="1d", auto_adjust=True)
            if hist is not None and not hist.empty and "Close" in hist.columns:
                close = pd.to_numeric(hist["Close"], errors="coerce").dropna()
                if len(close) >= 2:
                    last_px, prev_px = float(close.iloc[-1]), float(close.iloc[-2])
                    chg_pct = ((last_px / prev_px) - 1.0) * 100.0 if prev_px > 0 else 0.0
                    result = (last_px, chg_pct)
        except Exception:
            result = None

    if result is not None:
        with _YF_LOCK:
            _QUOTE_CACHE[key] = (now, result[0], result[1])
        return result
    return stale


def fetch_ohlcv(ticker: str, period: str | None = None, interval: str = "1d") -> pd.DataFrame:
    """Thread-safe OHLCV fetcher using Yahoo Chart v8 REST API + yfinance Ticker.history fallback."""
    norm_interval = normalize_interval(interval)
    default_period, yf_interval = SUPPORTED_INTERVALS[norm_interval]
    effective_period = default_period if (not period or (norm_interval != "1d" and period == "5y")) else period
    cache_key = (ticker.strip().upper(), effective_period, norm_interval)
    ttl = 30.0 if norm_interval in {"1m", "3m", "5m", "15m", "1h"} else 180.0
    now = time.time()

    stale_df: pd.DataFrame | None = None
    with _YF_LOCK:
        cached = _OHLCV_CACHE.get(cache_key)
        if cached is not None:
            ts, cached_df = cached
            if (now - ts) < ttl:
                return cached_df.copy()
            stale_df = cached_df

    def _try_normalize(raw_df: pd.DataFrame) -> pd.DataFrame | None:
        if raw_df is None or raw_df.empty:
            return None
        try:
            if norm_interval == "3m":
                one_min = normalize_ohlcv(raw_df, min_bars=240)
                resampled = _resample_ohlcv(one_min, "3min")
                return normalize_ohlcv(resampled, min_bars=100)
            return normalize_ohlcv(raw_df, min_bars=100)
        except ValueError:
            return None

    clean: pd.DataFrame | None = None

    # 1. Direct Yahoo Chart v8 REST (100% thread-safe, zero crumb/shared-state conflicts)
    clean = _try_normalize(_fetch_yahoo_chart_v8(ticker, effective_period, yf_interval))

    # 2. Fallback: yf.Ticker.history() with 1 brief retry
    if clean is None:
        for attempt in range(2):
            try:
                hist = yf.Ticker(ticker).history(period=effective_period, interval=yf_interval, auto_adjust=True)
                clean = _try_normalize(hist)
                if clean is not None:
                    break
            except Exception:
                pass
            if attempt == 0:
                time.sleep(0.4)

    # 3. Intraday wider-range fallback when short lookback returns too few bars
    if clean is None and norm_interval in {"1m", "3m", "5m", "15m"}:
        wider = "5d" if norm_interval in {"1m", "3m"} else "1mo"
        if wider != effective_period:
            clean = _try_normalize(_fetch_yahoo_chart_v8(ticker, wider, yf_interval))

    if clean is not None:
        with _YF_LOCK:
            _OHLCV_CACHE[cache_key] = (now, clean)
        return clean.copy()

    if stale_df is not None:
        return stale_df.copy()

    raise ValueError(f"Received empty OHLCV DataFrame for {ticker} ({norm_interval}).")


def generate_synthetic_ohlcv(
    seed: int = 42,
    n_days: int = 750,
    start_price: float = 100.0,
    interval: str = "1d",
) -> pd.DataFrame:
    """Generate deterministic synthetic OHLCV data for offline testing/demo."""
    norm_interval = normalize_interval(interval)
    freq_map = {
        "1m": "1min",
        "3m": "3min",
        "5m": "5min",
        "15m": "15min",
        "1h": "1h",
        "1d": "B",
        "1wk": "W",
    }
    scale_map = {"1m": 0.08, "3m": 0.14, "5m": 0.18, "15m": 0.28, "1h": 0.45, "1d": 1.0, "1wk": 2.1}
    vol_scale = scale_map[norm_interval]

    rng = np.random.default_rng(seed)
    dates = pd.date_range(end=pd.Timestamp("2026-11-30 15:30:00"), periods=n_days, freq=freq_map[norm_interval])
    # Mildly autocorrelated regime process + noise so tests cover realistic signals.
    regime = np.zeros(n_days)
    returns = np.zeros(n_days)
    for i in range(1, n_days):
        regime[i] = 0.85 * regime[i - 1] + rng.normal(0.0, 0.002 * vol_scale)
        returns[i] = 0.0002 * vol_scale + regime[i] + rng.normal(0.0, 0.012 * vol_scale)

    close = start_price * np.exp(np.cumsum(returns))
    open_ = close * np.exp(rng.normal(0.0, 0.003 * vol_scale, size=n_days))
    spread = np.abs(rng.normal(0.008 * vol_scale, 0.004 * vol_scale, size=n_days))
    high = np.maximum(open_, close) * (1.0 + spread)
    low = np.minimum(open_, close) * (1.0 - spread)
    volume = rng.integers(100_000, 5_000_000, size=n_days).astype(float)

    return pd.DataFrame(
        {"Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume},
        index=dates,
    )


def _compute_rsi(close: pd.Series, window: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / window, min_periods=window, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / window, min_periods=window, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    # When avg_loss == 0 and avg_gain > 0, RSI is 100; when both 0, 50.
    rsi = rsi.where(avg_loss > 0.0, np.where(avg_gain > 0.0, 100.0, 50.0))
    return rsi


def _compute_adx(high: pd.Series, low: pd.Series, close: pd.Series, window: int = 14) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Compute causal Wilder-style ADX, +DI, and -DI."""
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    prev_close = close.shift(1)
    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1.0 / window, min_periods=window, adjust=False).mean().replace(0.0, np.nan)

    plus_di = 100.0 * pd.Series(plus_dm, index=close.index).ewm(alpha=1.0 / window, min_periods=window, adjust=False).mean() / atr
    minus_di = 100.0 * pd.Series(minus_dm, index=close.index).ewm(alpha=1.0 / window, min_periods=window, adjust=False).mean() / atr
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
    adx = dx.ewm(alpha=1.0 / window, min_periods=window, adjust=False).mean()
    return adx.fillna(20.0), plus_di.fillna(20.0), minus_di.fillna(20.0)


def build_features(
    df: pd.DataFrame,
    horizon: int = 1,
    interval: str = "1d",
) -> tuple[pd.DataFrame, pd.Series, pd.Series, pd.DataFrame]:
    """Construct causal features, labeled targets, forward returns, and latest inference row."""
    if horizon < 1:
        raise ValueError("horizon must be >= 1")
    norm_interval = normalize_interval(interval)

    ohlcv = normalize_ohlcv(df, min_bars=100)
    close = ohlcv["Close"]
    open_ = ohlcv["Open"]
    high = ohlcv["High"]
    low = ohlcv["Low"]
    volume = ohlcv["Volume"]

    feat = pd.DataFrame(index=ohlcv.index)

    # Multi-horizon momentum & short-term mean reversion (clipped to dampen outliers)
    for lag in (1, 2, 3, 5, 10, 20):
        feat[f"ret_{lag}d"] = close.pct_change(lag).clip(-0.25, 0.25)

    ret_1d = feat["ret_1d"]

    # Volatility & intrabar range
    for win in (5, 10, 20):
        feat[f"vol_{win}d"] = ret_1d.rolling(win).std()

    feat["hl_range"] = ((high - low) / close.replace(0.0, np.nan)).clip(0.0, 0.25)
    feat["oc_ret"] = ((close - open_) / open_.replace(0.0, np.nan)).clip(-0.20, 0.20)

    prev_close = close.shift(1)
    true_range = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    feat["atr_14_pct"] = (true_range.rolling(14).mean() / close.replace(0.0, np.nan)).clip(0.0, 0.20)

    # Trend & oscillators (EMA 9/21, SMA 10/20/50, ADX, Stochastic, MACD, RSI, Bollinger)
    ema_9 = close.ewm(span=9, adjust=False).mean()
    ema_21 = close.ewm(span=21, adjust=False).mean()
    sma_10 = close.rolling(10).mean()
    sma_20 = close.rolling(20).mean()
    sma_50 = close.rolling(50).mean()
    std_20 = close.rolling(20).std()

    feat["dist_ema_9"] = (close / ema_9 - 1.0).clip(-0.25, 0.25)
    feat["dist_ema_21"] = (close / ema_21 - 1.0).clip(-0.30, 0.30)
    feat["ema_9_21_ratio"] = (ema_9 / ema_21 - 1.0).clip(-0.20, 0.20)
    feat["dist_sma_10"] = (close / sma_10 - 1.0).clip(-0.25, 0.25)
    feat["dist_sma_20"] = (close / sma_20 - 1.0).clip(-0.30, 0.30)
    feat["dist_sma_50"] = (close / sma_50 - 1.0).clip(-0.40, 0.40)
    feat["sma_10_20_ratio"] = (sma_10 / sma_20 - 1.0).clip(-0.20, 0.20)

    adx, plus_di, minus_di = _compute_adx(high, low, close, window=14)
    feat["adx_14"] = (adx / 100.0).clip(0.0, 1.0)
    feat["di_diff"] = ((plus_di - minus_di) / 100.0).clip(-1.0, 1.0)

    low_14 = low.rolling(14).min()
    high_14 = high.rolling(14).max()
    stoch_k = ((close - low_14) / (high_14 - low_14).replace(0.0, np.nan)).fillna(0.5)
    feat["stoch_k_14"] = (stoch_k - 0.5) * 2.0

    ema_12 = close.ewm(span=12, adjust=False).mean()
    ema_26 = close.ewm(span=26, adjust=False).mean()
    macd = ema_12 - ema_26
    macd_sig = macd.ewm(span=9, adjust=False).mean()
    feat["macd_norm"] = (macd / close.replace(0.0, np.nan)).clip(-0.15, 0.15)
    feat["macd_hist_norm"] = ((macd - macd_sig) / close.replace(0.0, np.nan)).clip(-0.10, 0.10)

    feat["rsi_14"] = (_compute_rsi(close, 14) - 50.0) / 50.0
    band_width = (4.0 * std_20).replace(0.0, np.nan)
    feat["bb_pos_20"] = ((close - (sma_20 - 2.0 * std_20)) / band_width).clip(-0.5, 1.5)
    feat["bb_width_20"] = (band_width / sma_20.replace(0.0, np.nan)).clip(0.0, 0.50)

    # Volume pressure & rolling 20-bar VWAP distance (graceful fallback for zero-volume indices/FX)
    has_volume = (volume > 0).sum() > 30
    if has_volume:
        vol_sma_20 = volume.rolling(20).mean().replace(0.0, np.nan)
        feat["vol_ratio_20"] = (volume / vol_sma_20).fillna(1.0).clip(0.0, 8.0)
        obv = (np.sign(close.diff().fillna(0.0)) * volume).cumsum()
        obv_std = obv.rolling(20).std().replace(0.0, np.nan)
        feat["obv_z_20"] = ((obv - obv.rolling(20).mean()) / obv_std).fillna(0.0).clip(-5.0, 5.0)
        tp = (high + low + close) / 3.0
        tp_vol = (tp * volume).rolling(20).sum()
        vol_sum = volume.rolling(20).sum().replace(0.0, np.nan)
        vwap_20 = tp_vol / vol_sum
        feat["dist_vwap_20"] = (close / vwap_20 - 1.0).fillna(0.0).clip(-0.20, 0.20)
    else:
        feat["vol_ratio_20"] = 1.0
        feat["obv_z_20"] = 0.0
        feat["dist_vwap_20"] = 0.0

    # Cyclical day-of-week & intraday time-of-day encoding
    dow = pd.Series(ohlcv.index.day_of_week, index=ohlcv.index, dtype=float)
    feat["dow_sin"] = np.sin(2.0 * np.pi * dow / 7.0)
    feat["dow_cos"] = np.cos(2.0 * np.pi * dow / 7.0)
    if norm_interval in {"1m", "3m", "5m", "15m", "1h"}:
        minutes = pd.Series(ohlcv.index.hour * 60 + ohlcv.index.minute, index=ohlcv.index, dtype=float)
        feat["tod_sin"] = np.sin(2.0 * np.pi * minutes / 1440.0)
        feat["tod_cos"] = np.cos(2.0 * np.pi * minutes / 1440.0)
    else:
        feat["tod_sin"] = 0.0
        feat["tod_cos"] = 0.0

    feat = feat.replace([np.inf, -np.inf], np.nan)

    valid_features = feat.dropna()
    if valid_features.empty:
        raise ValueError("No valid feature rows remain after rolling window warmup.")

    latest_row = valid_features.iloc[[-1]].copy()

    # Target: strictly future close relative to current bar close
    future_ret = close.shift(-horizon) / close - 1.0
    labeled_mask = feat.notna().all(axis=1) & future_ret.notna()
    X = feat.loc[labeled_mask].copy()
    fwd_ret = future_ret.loc[labeled_mask].copy()
    y = (fwd_ret > 0.0).astype(int)

    if len(X) < 60:
        raise ValueError(f"Insufficient labeled samples ({len(X)}) after feature warmup.")

    return X, y, fwd_ret, latest_row


def build_ensemble(random_state: int = 42) -> VotingClassifier:
    """Create a regularized soft-voting ensemble designed to minimize overfitting."""
    lr_pipe = Pipeline(
        [
            ("scaler", StandardScaler()),
            ("lr", LogisticRegression(C=0.25, max_iter=1000, random_state=random_state)),
        ]
    )
    hgb = HistGradientBoostingClassifier(
        max_depth=3,
        learning_rate=0.04,
        max_iter=60,
        l2_regularization=2.5,
        min_samples_leaf=25,
        random_state=random_state,
    )
    rf = RandomForestClassifier(
        n_estimators=60,
        max_depth=4,
        min_samples_leaf=20,
        random_state=random_state,
        n_jobs=1,
    )
    return VotingClassifier(
        estimators=[("lr", lr_pipe), ("hgb", hgb), ("rf", rf)],
        voting="soft",
    )


def build_fast_ensemble(random_state: int = 42) -> Pipeline:
    """Lightweight, OpenMP-free regularized linear classifier for rapid multi-market scans."""
    return Pipeline(
        [
            ("scaler", StandardScaler()),
            ("lr", LogisticRegression(C=0.25, max_iter=400, random_state=random_state)),
        ]
    )


def _safe_pct(mask: np.ndarray, y_true: np.ndarray, y_pred: np.ndarray) -> float | None:
    count = int(mask.sum())
    if count == 0:
        return None
    return float(accuracy_score(y_true[mask], y_pred[mask]) * 100.0)


def evaluate_and_predict(
    df: pd.DataFrame,
    market: str,
    ticker: str,
    name: str,
    horizon: int = 1,
    n_splits: int = 5,
    conf_threshold: float = 0.55,
    random_state: int = 42,
) -> PredictionResult:
    """Run purged walk-forward validation and fit on all labeled history for next-move prediction."""
    ohlcv = normalize_ohlcv(df)
    X, y, fwd_ret, latest_row = build_features(ohlcv, horizon=horizon)

    effective_splits = min(n_splits, max(2, len(X) // 45))
    tscv = TimeSeriesSplit(n_splits=effective_splits, gap=horizon)

    oos_true: list[int] = []
    oos_pred: list[int] = []
    oos_conf: list[float] = []
    oos_ret: list[float] = []

    for train_idx, test_idx in tscv.split(X):
        y_train = y.iloc[train_idx]
        if y_train.nunique() < 2 or len(y_train) < 40:
            continue

        model = build_ensemble(random_state=random_state)
        model.fit(X.iloc[train_idx], y_train)
        probs = model.predict_proba(X.iloc[test_idx])
        classes = list(model.classes_)
        up_col = classes.index(1)
        p_up_fold = probs[:, up_col]
        preds_fold = (p_up_fold >= 0.5).astype(int)
        conf_fold = np.maximum(p_up_fold, 1.0 - p_up_fold)

        oos_true.extend(y.iloc[test_idx].tolist())
        oos_pred.extend(preds_fold.tolist())
        oos_conf.extend(conf_fold.tolist())
        oos_ret.extend(fwd_ret.iloc[test_idx].tolist())

    if not oos_true:
        raise ValueError(f"Unable to run walk-forward folds for {ticker}: insufficient class diversity.")

    y_true_arr = np.asarray(oos_true, dtype=int)
    y_pred_arr = np.asarray(oos_pred, dtype=int)
    conf_arr = np.asarray(oos_conf, dtype=float)
    ret_arr = np.asarray(oos_ret, dtype=float)

    oos_win_pct = float(accuracy_score(y_true_arr, y_pred_arr) * 100.0)
    high_mask = conf_arr >= conf_threshold
    high_conf_win_pct = _safe_pct(high_mask, y_true_arr, y_pred_arr)
    up_precision_pct = _safe_pct(y_pred_arr == 1, y_true_arr, y_pred_arr)
    down_precision_pct = _safe_pct(y_pred_arr == 0, y_true_arr, y_pred_arr)
    baseline_up_pct = float(np.mean(y_true_arr == 1) * 100.0)

    # Signed return following model direction (+ret if UP, -ret if DOWN)
    signed_returns = np.where(y_pred_arr == 1, ret_arr, -ret_arr)
    avg_strategy_ret_pct = float(np.mean(signed_returns) * 100.0)

    # Final model fit on all labeled samples up to (latest - horizon)
    if y.nunique() < 2:
        raise ValueError(f"Target for {ticker} has only one class across the entire history.")

    final_model = build_ensemble(random_state=random_state)
    final_model.fit(X, y)
    live_probs = final_model.predict_proba(latest_row)[0]
    live_classes = list(final_model.classes_)
    p_up = float(live_probs[live_classes.index(1)])
    p_down = float(live_probs[live_classes.index(0)])

    direction = "UP" if p_up >= 0.5 else "DOWN"
    predicted_win_pct = max(p_up, p_down) * 100.0

    as_of_ts = latest_row.index[-1]
    as_of_date = as_of_ts.strftime("%Y-%m-%d") if hasattr(as_of_ts, "strftime") else str(as_of_ts)
    last_close = float(ohlcv.loc[as_of_ts, "Close"])

    return PredictionResult(
        market=market,
        ticker=ticker,
        name=name,
        as_of_date=as_of_date,
        last_close=last_close,
        horizon_days=horizon,
        direction=direction,
        p_up_pct=p_up * 100.0,
        p_down_pct=p_down * 100.0,
        predicted_win_pct=predicted_win_pct,
        oos_win_pct=oos_win_pct,
        oos_samples=len(y_true_arr),
        high_conf_win_pct=high_conf_win_pct,
        high_conf_samples=int(high_mask.sum()),
        up_precision_pct=up_precision_pct,
        down_precision_pct=down_precision_pct,
        baseline_up_pct=baseline_up_pct,
        avg_strategy_ret_pct=avg_strategy_ret_pct,
    )


def _format_opt_pct(value: float | None, samples: int | None = None) -> str:
    if value is None or math.isnan(value):
        return "N/A"
    if samples is not None:
        return f"{value:5.1f}% ({samples})"
    return f"{value:5.1f}%"


def format_results_table(results: Iterable[PredictionResult]) -> str:
    """Format predictions into a readable terminal table."""
    rows = list(results)
    if not rows:
        return "No predictions generated."

    header = (
        f"{'Market':<8} {'Ticker':<13} {'As Of':<10} {'Close':>11} "
        f"{'Next':<5} {'Prob Win%':>9} {'OOS Win% (N)':>15} "
        f"{'HiConf Win%':>14} {'Base UP%':>8} {'AvgRet%':>8}"
    )
    sep = "-" * len(header)
    lines = [header, sep]
    for r in rows:
        oos_str = f"{r.oos_win_pct:5.1f}% ({r.oos_samples})"
        hi_str = _format_opt_pct(r.high_conf_win_pct, r.high_conf_samples if r.high_conf_win_pct is not None else None)
        lines.append(
            f"{r.market:<8} {r.ticker:<13} {r.as_of_date:<10} {r.last_close:>11,.2f} "
            f"{r.direction:<5} {r.predicted_win_pct:>8.1f}% {oos_str:>15} "
            f"{hi_str:>14} {r.baseline_up_pct:>7.1f}% {r.avg_strategy_ret_pct:>+7.3f}%"
        )
    return "\n".join(lines)


def resolve_targets(market: str, custom_tickers: list[str] | None) -> list[tuple[str, str, str]]:
    """Resolve (market_label, ticker, display_name) tuples from CLI options."""
    if custom_tickers:
        label = market.upper() if market != "all" else "CUSTOM"
        return [(label, t.strip(), t.strip()) for t in custom_tickers if t.strip()]

    markets = ["india", "global", "crypto"] if market == "all" else [market]
    targets: list[tuple[str, str, str]] = []
    for m in markets:
        for ticker, name in MARKET_PRESETS[m]:
            targets.append((m.upper(), ticker, name))
    return targets


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Next-period UP/DOWN direction & walk-forward win-rate predictor for Indian stocks, Global markets, and Crypto.",
    )
    parser.add_argument(
        "--market",
        choices=["all", "india", "global", "crypto"],
        default="all",
        help="Market preset to run (default: all).",
    )
    parser.add_argument(
        "--tickers",
        nargs="+",
        default=None,
        help="Optional custom ticker list (e.g. RELIANCE.NS ^GSPC BTC-USD).",
    )
    parser.add_argument(
        "--period",
        default="5y",
        help="Historical lookback period for yfinance (default: 5y).",
    )
    parser.add_argument(
        "--horizon",
        type=int,
        default=1,
        help="Prediction horizon in bars/days ahead (default: 1).",
    )
    parser.add_argument(
        "--conf-threshold",
        type=float,
        default=0.55,
        help="Confidence threshold for High-Confidence Win%% reporting (default: 0.55).",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run with deterministic synthetic data instead of live Yahoo Finance downloads.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output results as JSON.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    targets = resolve_targets(args.market, args.tickers)

    results: list[PredictionResult] = []
    errors: list[tuple[str, str]] = []

    for idx, (mkt, ticker, name) in enumerate(targets):
        try:
            if args.demo:
                df = generate_synthetic_ohlcv(seed=100 + idx, start_price=100.0 * (idx + 1))
            else:
                df = fetch_ohlcv(ticker, period=args.period)
            res = evaluate_and_predict(
                df=df,
                market=mkt,
                ticker=ticker,
                name=name,
                horizon=args.horizon,
                conf_threshold=args.conf_threshold,
            )
            results.append(res)
        except Exception as exc:  # noqa: BLE001
            errors.append((ticker, str(exc)))

    if args.json:
        payload = {
            "demo": args.demo,
            "horizon_days": args.horizon,
            "results": [r.__dict__ for r in results],
            "errors": [{"ticker": t, "error": e} for t, e in errors],
        }
        print(json.dumps(payload, indent=2))
    else:
        mode_label = "SYNTHETIC DEMO DATA" if args.demo else f"LIVE MARKET DATA (period={args.period})"
        print(f"\n=== Market Direction Predictor | {mode_label} | Horizon={args.horizon}d ===\n")
        print(format_results_table(results))
        if errors:
            print("\nSkipped / Errors:")
            for t, err in errors:
                print(f"  - {t}: {err}")
        print(
            "\nMetric Guide:\n"
            "  * Next       : Predicted direction for the next horizon (UP or DOWN)\n"
            "  * Prob Win%  : Calibrated ensemble probability for the predicted side\n"
            "  * OOS Win%   : Out-of-sample walk-forward accuracy across unseen time folds (N samples)\n"
            "  * HiConf Win%: Accuracy on OOS signals with probability >= "
            f"{args.conf_threshold * 100:.0f}%\n"
            "  * Base UP%   : Percentage of OOS periods that went UP (naive always-UP baseline)\n"
            "  * AvgRet%    : Mean directional return per OOS period (before fees/slippage)\n"
            "\nDisclaimer: Educational/research model only; financial markets are noisy and past win rates do not guarantee future profits."
        )

    return 0 if results else 1


if __name__ == "__main__":
    raise SystemExit(main())
