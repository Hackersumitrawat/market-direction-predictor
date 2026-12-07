"""Broker connectors for Paper Trading, CoinDCX (Crypto), and Zerodha Kite Connect (NSE Intraday & NFO F&O)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
import time
from typing import Any
from urllib.parse import urlencode

import httpx
import pandas as pd


COINDCX_PUBLIC_BASE = "https://public.coindcx.com"
COINDCX_API_BASE = "https://api.coindcx.com"
KITE_API_BASE = "https://api.kite.trade"
KITE_LOGIN_URL = "https://kite.zerodha.com/connect/login"


@dataclass
class BrokerCredentials:
    """In-memory / env-backed broker credentials (never written to git)."""

    coindcx_api_key: str = os.getenv("COINDCX_API_KEY", "").strip()
    coindcx_api_secret: str = os.getenv("COINDCX_API_SECRET", "").strip()
    zerodha_api_key: str = os.getenv("ZERODHA_API_KEY", "").strip()
    zerodha_api_secret: str = os.getenv("ZERODHA_API_SECRET", "").strip()
    zerodha_access_token: str = os.getenv("ZERODHA_ACCESS_TOKEN", "").strip()


_CREDS = BrokerCredentials()
_EXECUTION_LOG: list[dict[str, Any]] = []


def get_broker_status() -> dict[str, Any]:
    """Return non-sensitive connection status for Paper, CoinDCX, and Zerodha Kite."""
    login_url = (
        f"{KITE_LOGIN_URL}?v=3&api_key={_CREDS.zerodha_api_key}"
        if _CREDS.zerodha_api_key
        else ""
    )
    return {
        "paper": {"connected": True, "mode": "PAPER / SIMULATED"},
        "coindcx": {
            "connected": bool(_CREDS.coindcx_api_key and _CREDS.coindcx_api_secret),
            "supports": ["CRYPTO_SPOT"],
            "note": "CoinDCX supports Crypto pairs (INR/USDT). Forex pairs use market data / TradingView only.",
        },
        "zerodha": {
            "has_api_key": bool(_CREDS.zerodha_api_key),
            "connected": bool(_CREDS.zerodha_api_key and _CREDS.zerodha_access_token),
            "login_url": login_url,
            "supports": ["NSE_MIS_INTRADAY", "NSE_CNC", "NFO_FUTURES_OPTIONS"],
        },
    }


def update_broker_credentials(
    coindcx_api_key: str | None = None,
    coindcx_api_secret: str | None = None,
    zerodha_api_key: str | None = None,
    zerodha_api_secret: str | None = None,
    zerodha_access_token: str | None = None,
    zerodha_request_token: str | None = None,
) -> dict[str, Any]:
    """Update session broker credentials and optionally exchange Zerodha request_token."""
    if coindcx_api_key is not None:
        _CREDS.coindcx_api_key = coindcx_api_key.strip()
    if coindcx_api_secret is not None:
        _CREDS.coindcx_api_secret = coindcx_api_secret.strip()
    if zerodha_api_key is not None:
        _CREDS.zerodha_api_key = zerodha_api_key.strip()
    if zerodha_api_secret is not None:
        _CREDS.zerodha_api_secret = zerodha_api_secret.strip()
    if zerodha_access_token is not None:
        _CREDS.zerodha_access_token = zerodha_access_token.strip()

    if zerodha_request_token and zerodha_request_token.strip():
        if not (_CREDS.zerodha_api_key and _CREDS.zerodha_api_secret):
            raise ValueError("Zerodha API Key and API Secret are required to exchange request_token.")
        session_data = zerodha_generate_session(
            api_key=_CREDS.zerodha_api_key,
            api_secret=_CREDS.zerodha_api_secret,
            request_token=zerodha_request_token.strip(),
        )
        _CREDS.zerodha_access_token = str(session_data["access_token"])

    return get_broker_status()


def map_ticker_to_coindcx_pair(ticker: str, quote: str = "USDT") -> str:
    """Convert Yahoo crypto ticker (e.g. BTC-USD) into CoinDCX market pair (e.g. B-BTC_USDT or BTCINR)."""
    clean = ticker.strip().upper()
    if clean.startswith("B-") or clean.endswith(("INR", "USDT")):
        return clean
    base = clean.split("-")[0] if "-" in clean else clean
    q = quote.strip().upper()
    if q == "INR":
        return f"{base}INR"
    return f"B-{base}_USDT"


def map_ticker_to_zerodha_symbol(ticker: str) -> tuple[str, str]:
    """Map Yahoo India ticker into (exchange, tradingsymbol) for NSE Equity / NFO index hint."""
    clean = ticker.strip().upper()
    if clean in {"^NSEI", "NIFTY", "NIFTY50"}:
        return "NFO", "NIFTY (Select active Futures/Options contract via NFO Lookup)"
    if clean in {"^NSEBANK", "BANKNIFTY"}:
        return "NFO", "BANKNIFTY (Select active Futures/Options contract via NFO Lookup)"
    if clean.endswith(".NS"):
        return "NSE", clean[:-3]
    if clean.endswith(".BO"):
        return "BSE", clean[:-3]
    return "NSE", clean


def fetch_coindcx_candles(pair: str = "B-BTC_USDT", interval: str = "15m", limit: int = 200) -> list[dict[str, Any]]:
    """Fetch public OHLCV candles from CoinDCX (no auth required)."""
    iv_map = {"1m": "1m", "3m": "1m", "5m": "5m", "15m": "15m", "1h": "1h", "1d": "1d"}
    cdx_iv = iv_map.get(interval.lower(), "15m")
    resp = httpx.get(
        f"{COINDCX_PUBLIC_BASE}/market_data/candles",
        params={"pair": pair, "interval": cdx_iv, "limit": min(1000, max(10, limit))},
        timeout=15.0,
    )
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list):
        raise ValueError(f"Unexpected CoinDCX candles response: {data}")
    return data


def _coindcx_signed_post(path: str, payload: dict[str, Any]) -> dict[str, Any] | list[Any]:
    if not (_CREDS.coindcx_api_key and _CREDS.coindcx_api_secret):
        raise ValueError("CoinDCX API Key and Secret are not configured.")
    body = dict(payload)
    body["timestamp"] = int(round(time.time() * 1000))
    json_body = json.dumps(body, separators=(",", ":"))
    signature = hmac.new(
        _CREDS.coindcx_api_secret.encode("utf-8"),
        json_body.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "X-AUTH-APIKEY": _CREDS.coindcx_api_key,
        "X-AUTH-SIGNATURE": signature,
    }
    resp = httpx.post(f"{COINDCX_API_BASE}{path}", content=json_body, headers=headers, timeout=20.0)
    resp.raise_for_status()
    return resp.json()


def coindcx_place_order(
    market: str,
    side: str,
    quantity: float,
    order_type: str = "market_order",
    price_per_unit: float | None = None,
) -> dict[str, Any]:
    """Place a live spot order on CoinDCX Exchange v1 API."""
    body: dict[str, Any] = {
        "side": side.lower(),
        "order_type": order_type,
        "market": market,
        "total_quantity": round(float(quantity), 6),
    }
    if order_type == "limit_order":
        if price_per_unit is None or price_per_unit <= 0:
            raise ValueError("price_per_unit is required for CoinDCX limit_order.")
        body["price_per_unit"] = float(price_per_unit)
    res = _coindcx_signed_post("/exchange/v1/orders/create", body)
    return {"broker": "COINDCX", "response": res}


def zerodha_generate_session(api_key: str, api_secret: str, request_token: str) -> dict[str, Any]:
    """Exchange Zerodha request_token for daily access_token via Kite v3 /session/token."""
    checksum = hashlib.sha256(f"{api_key}{request_token}{api_secret}".encode("utf-8")).hexdigest()
    resp = httpx.post(
        f"{KITE_API_BASE}/session/token",
        headers={"X-Kite-Version": "3", "Content-Type": "application/x-www-form-urlencoded"},
        data=urlencode({
            "api_key": api_key,
            "request_token": request_token,
            "checksum": checksum,
        }),
        timeout=20.0,
    )
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("status") != "success" or "data" not in payload:
        raise ValueError(f"Zerodha session exchange failed: {payload}")
    return payload["data"]


def _kite_headers() -> dict[str, str]:
    if not (_CREDS.zerodha_api_key and _CREDS.zerodha_access_token):
        raise ValueError("Zerodha API Key and Access Token are not configured.")
    return {
        "X-Kite-Version": "3",
        "Authorization": f"token {_CREDS.zerodha_api_key}:{_CREDS.zerodha_access_token}",
    }


def zerodha_fetch_nfo_contracts(underlying: str = "NIFTY", limit: int = 25) -> list[dict[str, Any]]:
    """Fetch active NFO Futures & Options contracts and lot sizes from Kite Connect."""
    headers = _kite_headers()
    resp = httpx.get(f"{KITE_API_BASE}/instruments/NFO", headers=headers, timeout=25.0)
    resp.raise_for_status()
    from io import StringIO
    df = pd.read_csv(StringIO(resp.text))
    sym = underlying.strip().upper()
    filtered = df[df["name"].astype(str).str.upper() == sym].copy()
    filtered = filtered.sort_values(by=["expiry", "instrument_type", "strike"]).head(limit)
    return [
        {
            "tradingsymbol": str(r["tradingsymbol"]),
            "name": str(r["name"]),
            "expiry": str(r["expiry"]),
            "instrument_type": str(r["instrument_type"]),
            "strike": float(r["strike"]) if pd.notna(r["strike"]) else 0.0,
            "lot_size": int(r["lot_size"]),
        }
        for _, r in filtered.iterrows()
    ]


def zerodha_place_order(
    exchange: str,
    tradingsymbol: str,
    transaction_type: str,
    quantity: int,
    product: str = "MIS",
    order_type: str = "MARKET",
    price: float | None = None,
    trigger_price: float | None = None,
) -> dict[str, Any]:
    """Place a live NSE Intraday (MIS/CNC) or NFO F&O (MIS/NRML) order via Zerodha Kite v3."""
    headers = _kite_headers()
    headers["Content-Type"] = "application/x-www-form-urlencoded"
    form: dict[str, Any] = {
        "exchange": exchange.upper(),
        "tradingsymbol": tradingsymbol.strip().upper(),
        "transaction_type": transaction_type.upper(),
        "quantity": int(quantity),
        "product": product.upper(),
        "order_type": order_type.upper(),
        "validity": "DAY",
    }
    if price is not None and order_type.upper() in {"LIMIT", "SL"}:
        form["price"] = round(float(price), 2)
    if trigger_price is not None and order_type.upper() in {"SL", "SL-M"}:
        form["trigger_price"] = round(float(trigger_price), 2)

    resp = httpx.post(
        f"{KITE_API_BASE}/orders/regular",
        headers=headers,
        data=urlencode(form),
        timeout=20.0,
    )
    resp.raise_for_status()
    return {"broker": "ZERODHA", "response": resp.json()}


def execute_quant_order(
    broker: str,
    ticker: str,
    side: str,
    quantity: float,
    strategy_name: str,
    entry_price: float,
    stop_loss: float,
    take_profit: float,
    risk_pct: float,
    tradingsymbol: str | None = None,
    exchange: str = "NSE",
    product: str = "MIS",
    order_type: str = "MARKET",
    coindcx_quote: str = "USDT",
    confirm_live: bool = False,
) -> dict[str, Any]:
    """Route a quant trade signal to Paper mode (default) or live CoinDCX / Zerodha Kite."""
    norm_broker = broker.strip().upper()
    norm_side = side.strip().upper()
    if norm_side not in {"BUY", "SELL"}:
        raise ValueError("side must be BUY or SELL.")
    if quantity <= 0:
        raise ValueError("quantity must be > 0.")

    if norm_broker != "PAPER" and not confirm_live:
        raise ValueError("Live broker execution requires confirm_live=True safety arming.")

    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    if norm_broker == "PAPER":
        ticket = {
            "id": f"SIM-{len(_EXECUTION_LOG) + 1:04d}",
            "timestamp": ts,
            "broker": "PAPER",
            "strategy": strategy_name,
            "symbol": tradingsymbol or ticker,
            "exchange": exchange,
            "product": product,
            "side": norm_side,
            "quantity": quantity,
            "order_type": order_type,
            "entry_price": entry_price,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "risk_pct": risk_pct,
            "status": "FILLED (PAPER SIM)",
        }
        _EXECUTION_LOG.append(ticket)
        return ticket

    if norm_broker == "COINDCX":
        pair = tradingsymbol.strip() if tradingsymbol else map_ticker_to_coindcx_pair(ticker, quote=coindcx_quote)
        cdx_type = "limit_order" if order_type.upper() == "LIMIT" else "market_order"
        res = coindcx_place_order(
            market=pair,
            side=norm_side.lower(),
            quantity=float(quantity),
            order_type=cdx_type,
            price_per_unit=entry_price if cdx_type == "limit_order" else None,
        )
        ticket = {
            "id": f"CDX-{len(_EXECUTION_LOG) + 1:04d}",
            "timestamp": ts,
            "broker": "COINDCX",
            "strategy": strategy_name,
            "symbol": pair,
            "exchange": "COINDCX",
            "product": "SPOT",
            "side": norm_side,
            "quantity": quantity,
            "order_type": cdx_type,
            "entry_price": entry_price,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "risk_pct": risk_pct,
            "status": "SUBMITTED",
            "broker_response": res["response"],
        }
        _EXECUTION_LOG.append(ticket)
        return ticket

    if norm_broker == "ZERODHA":
        exch, default_sym = map_ticker_to_zerodha_symbol(ticker)
        sym = tradingsymbol.strip().upper() if tradingsymbol else default_sym
        if "Select active" in sym:
            raise ValueError("Please specify exact NFO Futures/Options tradingsymbol (e.g. NIFTY26DECFUT) for Zerodha F&O.")
        res = zerodha_place_order(
            exchange=exchange or exch,
            tradingsymbol=sym,
            transaction_type=norm_side,
            quantity=max(1, int(round(quantity))),
            product=product,
            order_type=order_type,
            price=entry_price if order_type.upper() == "LIMIT" else None,
        )
        ticket = {
            "id": f"KITE-{len(_EXECUTION_LOG) + 1:04d}",
            "timestamp": ts,
            "broker": "ZERODHA",
            "strategy": strategy_name,
            "symbol": sym,
            "exchange": exchange or exch,
            "product": product,
            "side": norm_side,
            "quantity": int(round(quantity)),
            "order_type": order_type,
            "entry_price": entry_price,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "risk_pct": risk_pct,
            "status": "SUBMITTED",
            "broker_response": res["response"],
        }
        _EXECUTION_LOG.append(ticket)
        return ticket

    raise ValueError(f"Unsupported broker '{broker}'. Choose PAPER, COINDCX, or ZERODHA.")


def get_execution_log() -> list[dict[str, Any]]:
    return list(reversed(_EXECUTION_LOG[-50:]))
