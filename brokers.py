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
from fno_engine import reprice_fno_position_pnl
from predictor import fetch_recent_quote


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
_PAPER_STATE: dict[str, Any] = {
    "starting_capital": 100_000.0,
    "realized_pnl": 0.0,
    "open_positions": [],
    "closed_trades": [],
    "next_seq": 1,
}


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


def coindcx_get_balances() -> list[dict[str, Any]]:
    """Fetch authenticated CoinDCX spot wallet balances (non-zero currencies first)."""
    res = _coindcx_signed_post("/exchange/v1/users/balances", {})
    if not isinstance(res, list):
        raise ValueError(f"Unexpected CoinDCX balance response: {res}")
    non_zero: list[dict[str, Any]] = []
    for item in res:
        bal = float(item.get("balance") or 0.0)
        locked = float(item.get("locked_balance") or 0.0)
        if bal > 0.0 or locked > 0.0:
            non_zero.append({
                "currency": str(item.get("currency") or ""),
                "balance": bal,
                "locked_balance": locked,
            })
    return non_zero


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
    demo: bool = False,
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
        # Re-anchor to real live quote so stale chart prices cannot instantly trigger Stop Loss!
        sl_dist = abs(float(entry_price) - float(stop_loss))
        tp_dist = abs(float(take_profit) - float(entry_price))
        base_px = float(entry_price)
        if not demo:
            live_px = _fetch_live_quote(ticker.strip().upper(), base_px, demo=False)
            if live_px > 0 and abs(live_px - base_px) / max(1e-9, base_px) <= 0.20:
                base_px = live_px

        slip_mult = 1.0002 if norm_side == "BUY" else 0.9998
        fill_price = round(base_px * slip_mult, 4)
        if norm_side == "BUY":
            adj_sl = round(max(0.0001, fill_price - sl_dist), 4) if sl_dist > 0 else float(stop_loss)
            adj_tp = round(fill_price + tp_dist, 4) if tp_dist > 0 else float(take_profit)
        else:
            adj_sl = round(fill_price + sl_dist, 4) if sl_dist > 0 else float(stop_loss)
            adj_tp = round(max(0.0001, fill_price - tp_dist), 4) if tp_dist > 0 else float(take_profit)

        pos_id = f"SIM-{_PAPER_STATE['next_seq']:04d}"
        _PAPER_STATE["next_seq"] += 1

        position = {
            "id": pos_id,
            "timestamp": ts,
            "opened_ts": time.time(),
            "broker": "PAPER",
            "strategy": strategy_name,
            "ticker": ticker.strip().upper(),
            "symbol": tradingsymbol or ticker,
            "exchange": exchange,
            "product": product,
            "side": norm_side,
            "quantity": float(quantity),
            "order_type": order_type,
            "entry_price": fill_price,
            "live_price": fill_price,
            "stop_loss": adj_sl,
            "initial_stop_loss": adj_sl,
            "breakeven_locked": False,
            "take_profit": adj_tp,
            "risk_pct": float(risk_pct),
            "unrealized_pnl": 0.0,
            "unrealized_pnl_pct": 0.0,
            "status": "OPEN (LIVE PAPER)",
        }
        _PAPER_STATE["open_positions"].append(position)
        ticket = dict(position)
        ticket["status"] = "FILLED (LIVE PAPER)"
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


def _fetch_live_quote(ticker: str, fallback_price: float, demo: bool = False) -> float:
    if demo:
        return fallback_price
    try:
        quote_data = fetch_recent_quote(ticker)
        if quote_data is not None:
            return float(quote_data[0])
        return fallback_price
    except Exception:
        return fallback_price


def execute_fno_order(
    broker: str,
    fno_payload: dict[str, Any],
    fno_strategy_id: str,
    exchange: str | None = None,
    product: str = "NRML",
    order_type: str = "MARKET",
    confirm_live: bool = False,
) -> dict[str, Any]:
    """Execute a multi-leg F&O strategy in Paper mode or live Zerodha NFO/BFO."""
    norm_broker = broker.strip().upper()
    strat = next(
        (s for s in fno_payload.get("strategies", []) if s["id"] == fno_strategy_id),
        None,
    )
    if strat is None:
        raise ValueError(f"Unknown F&O strategy '{fno_strategy_id}'.")

    if norm_broker != "PAPER" and not confirm_live:
        raise ValueError("Live F&O execution requires confirm_live=True safety arming.")

    spec = fno_payload["spec"]
    ticker = str(fno_payload["ticker"]).upper()
    spot = float(fno_payload["spot"])
    legs = strat["legs"]
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    exch = (exchange or spec["exchange"] or "NFO").strip().upper()

    if norm_broker == "PAPER":
        pos_id = f"FNO-{_PAPER_STATE['next_seq']:04d}"
        _PAPER_STATE["next_seq"] += 1
        ml = strat["max_loss"]
        mp = strat["max_profit"]
        margin = float(strat["estimated_margin"])
        stop_loss = round(spot * 0.94, 4) if strat["bias"] == "BULLISH" else round(spot * 1.06, 4)
        take_profit = round(spot * 1.08, 4) if strat["bias"] == "BULLISH" else round(spot * 0.92, 4)

        position = {
            "id": pos_id,
            "timestamp": ts,
            "broker": "PAPER",
            "instrument_type": "FNO",
            "fno_strategy_id": strat["id"],
            "fno_strategy_name": strat["name"],
            "strategy": f"F&O: {strat['name']}",
            "ticker": ticker,
            "symbol": f"{spec['root']} {strat['name']} ({len(legs)}L)",
            "exchange": exch,
            "product": product,
            "side": "BUY" if strat["bias"] != "BEARISH" else "SELL",
            "quantity": float(fno_payload["lots"]),
            "lots": int(fno_payload["lots"]),
            "lot_size": spec["lot_size"],
            "legs": legs,
            "expiry_days": int(fno_payload["expiry_days"]),
            "iv_pct": float(fno_payload["iv_pct"]),
            "risk_free_rate": float(spec["risk_free_rate"]),
            "order_type": order_type,
            "entry_price": round(spot, 4),
            "entry_spot": round(spot, 4),
            "live_price": round(spot, 4),
            "live_spot": round(spot, 4),
            "entry_cost": float(strat["entry_cost"]),
            "estimated_margin": margin,
            "max_loss": ml,
            "max_profit": mp,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "risk_pct": 1.0,
            "unrealized_pnl": 0.0,
            "unrealized_pnl_pct": 0.0,
            "status": "OPEN (LIVE F&O PAPER)",
        }
        _PAPER_STATE["open_positions"].append(position)
        ticket = dict(position)
        ticket["status"] = f"FILLED F&O ({len(legs)} LEGS PAPER)"
        _EXECUTION_LOG.append(ticket)
        return ticket

    if norm_broker == "ZERODHA":
        if exch not in {"NFO", "BFO", "CDS", "MCX"}:
            exch = "NFO" if spec.get("region") == "INDIA" else exch
        responses: list[dict[str, Any]] = []
        for leg in legs:
            res = zerodha_place_order(
                exchange=exch,
                tradingsymbol=str(leg["symbol"]).upper(),
                transaction_type=str(leg["side"]).upper(),
                quantity=max(1, int(round(float(leg["qty"])))),
                product=product,
                order_type=order_type,
                price=float(leg["premium"]) if order_type.upper() == "LIMIT" else None,
            )
            responses.append({"leg": leg["symbol"], "response": res["response"]})
        ticket = {
            "id": f"KFNO-{len(_EXECUTION_LOG) + 1:04d}",
            "timestamp": ts,
            "broker": "ZERODHA",
            "instrument_type": "FNO",
            "strategy": f"F&O: {strat['name']}",
            "symbol": f"{spec['root']} {strat['name']} ({len(legs)}L)",
            "exchange": exch,
            "product": product,
            "side": "BUY" if strat["bias"] != "BEARISH" else "SELL",
            "quantity": int(fno_payload["lots"]),
            "order_type": order_type,
            "entry_price": round(spot, 4),
            "stop_loss": round(spot * 0.94, 4),
            "take_profit": round(spot * 1.08, 4),
            "status": f"SUBMITTED ({len(legs)} LEGS)",
            "broker_response": responses,
        }
        _EXECUTION_LOG.append(ticket)
        return ticket

    if norm_broker == "COINDCX":
        raise ValueError(
            "CoinDCX API connector is Spot-only. Use PAPER F&O SIM to test crypto Futures & Options strategies."
        )

    raise ValueError(f"Unsupported F&O broker '{broker}'. Choose PAPER or ZERODHA.")


def _finalize_paper_close(pos: dict[str, Any], exit_price: float, exit_reason: str) -> dict[str, Any]:
    if pos.get("instrument_type") == "FNO":
        pnl, pnl_pct = reprice_fno_position_pnl(pos, float(exit_price))
        fill_exit = round(float(exit_price), 4)
        entry_px = float(pos.get("entry_spot") or pos["entry_price"])
        qty = float(pos.get("lots") or pos["quantity"])
    else:
        slip_mult = 0.9998 if pos["side"] == "BUY" else 1.0002
        fill_exit = round(float(exit_price) * slip_mult, 4)
        entry_px = float(pos["entry_price"])
        qty = float(pos["quantity"])
        pnl = ((fill_exit - entry_px) * qty) if pos["side"] == "BUY" else ((entry_px - fill_exit) * qty)
        pnl_pct = ((fill_exit / entry_px) - 1.0) * 100.0 if pos["side"] == "BUY" else (1.0 - (fill_exit / entry_px)) * 100.0

    _PAPER_STATE["realized_pnl"] += pnl
    closed = {
        "id": pos["id"],
        "ticker": pos["ticker"],
        "symbol": pos["symbol"],
        "strategy": pos["strategy"],
        "side": pos["side"],
        "quantity": qty,
        "entry_price": entry_px,
        "exit_price": fill_exit,
        "exit_reason": exit_reason,
        "realized_pnl": round(pnl, 2),
        "realized_pnl_pct": round(pnl_pct, 2),
        "won": pnl > 0.0,
        "opened_at": pos["timestamp"],
        "closed_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
    }
    _PAPER_STATE["closed_trades"].append(closed)
    _EXECUTION_LOG.append({
        "id": f"{pos['id']}-X",
        "timestamp": closed["closed_at"],
        "broker": "PAPER",
        "strategy": pos["strategy"],
        "symbol": pos["symbol"],
        "exchange": pos.get("exchange", "NSE"),
        "product": pos.get("product", "MIS"),
        "side": "SELL" if pos["side"] == "BUY" else "BUY",
        "quantity": qty,
        "order_type": "MARKET",
        "entry_price": fill_exit,
        "stop_loss": pos["stop_loss"],
        "take_profit": pos["take_profit"],
        "risk_pct": pos["risk_pct"],
        "status": f"{exit_reason} ({pnl:+.2f})",
    })
    return closed


def get_paper_portfolio(refresh_prices: bool = True, demo: bool = False) -> dict[str, Any]:
    """Return live mark-to-market Paper Portfolio and auto-trigger SL/TP exits."""
    remaining: list[dict[str, Any]] = []
    newly_closed: list[dict[str, Any]] = []

    # Cache live quotes per ticker within one refresh call
    quote_cache: dict[str, float] = {}
    for pos in _PAPER_STATE["open_positions"]:
        tk = pos["ticker"]
        if refresh_prices:
            if tk not in quote_cache:
                quote_cache[tk] = _fetch_live_quote(tk, float(pos["live_price"]), demo=demo)
            live_px = quote_cache[tk]
        else:
            live_px = float(pos["live_price"])

        pos["live_price"] = round(live_px, 4)
        if pos.get("instrument_type") == "FNO":
            pos["live_spot"] = round(live_px, 4)
            unrl, unrl_pct = reprice_fno_position_pnl(pos, live_px)
            pos["unrealized_pnl"] = unrl
            pos["unrealized_pnl_pct"] = unrl_pct
            remaining.append(pos)
            continue

        entry_px = float(pos["entry_price"])
        init_sl = float(pos.get("initial_stop_loss", pos["stop_loss"]))
        init_risk = abs(entry_px - init_sl)
        # Auto-Breakeven trailing stop once trade moves >= +0.85R in favor
        if init_risk > 0 and not pos.get("breakeven_locked", False):
            if pos["side"] == "BUY" and live_px >= entry_px + 0.85 * init_risk:
                pos["stop_loss"] = round(entry_px * 1.0005, 4)
                pos["breakeven_locked"] = True
                pos["status"] = "OPEN (BE LOCKED)"
            elif pos["side"] == "SELL" and live_px <= entry_px - 0.85 * init_risk:
                pos["stop_loss"] = round(entry_px * 0.9995, 4)
                pos["breakeven_locked"] = True
                pos["status"] = "OPEN (BE LOCKED)"

        sl = float(pos["stop_loss"])
        tp = float(pos["take_profit"])
        age_sec = time.time() - float(pos.get("opened_ts", 0.0))
        sl_armed = demo or age_sec >= 20.0

        hit_reason: str | None = None
        if pos["side"] == "BUY":
            if sl_armed and live_px <= sl:
                hit_reason = "BE STOP HIT" if pos.get("breakeven_locked") else "AUTO SL HIT"
            elif live_px >= tp:
                hit_reason = "AUTO TP HIT"
        else:
            if sl_armed and live_px >= sl:
                hit_reason = "BE STOP HIT" if pos.get("breakeven_locked") else "AUTO SL HIT"
            elif live_px <= tp:
                hit_reason = "AUTO TP HIT"

        if hit_reason:
            newly_closed.append(_finalize_paper_close(pos, live_px, hit_reason))
            continue

        qty = float(pos["quantity"])
        unrl = ((live_px - entry_px) * qty) if pos["side"] == "BUY" else ((entry_px - live_px) * qty)
        unrl_pct = ((live_px / entry_px) - 1.0) * 100.0 if pos["side"] == "BUY" else (1.0 - (live_px / entry_px)) * 100.0
        pos["unrealized_pnl"] = round(unrl, 2)
        pos["unrealized_pnl_pct"] = round(unrl_pct, 2)
        remaining.append(pos)

    _PAPER_STATE["open_positions"] = remaining
    unrealized_total = sum(float(p["unrealized_pnl"]) for p in remaining)
    realized_total = float(_PAPER_STATE["realized_pnl"])
    starting = float(_PAPER_STATE["starting_capital"])
    equity = starting + realized_total + unrealized_total
    closed = list(reversed(_PAPER_STATE["closed_trades"][-50:]))
    wins = sum(1 for c in _PAPER_STATE["closed_trades"] if c["won"])
    total_closed = len(_PAPER_STATE["closed_trades"])
    win_pct = round((wins / total_closed) * 100.0, 1) if total_closed > 0 else None

    return {
        "starting_capital": round(starting, 2),
        "realized_pnl": round(realized_total, 2),
        "unrealized_pnl": round(unrealized_total, 2),
        "total_equity": round(equity, 2),
        "return_pct": round(((equity / starting) - 1.0) * 100.0, 2) if starting > 0 else 0.0,
        "closed_trades_count": total_closed,
        "win_pct": win_pct,
        "open_positions": remaining,
        "closed_trades": closed,
        "newly_closed": newly_closed,
    }


def close_paper_position(position_id: str, exit_price: float | None = None, demo: bool = False) -> dict[str, Any]:
    """Close an open paper position at live market price (or explicit exit_price)."""
    target_idx = next(
        (idx for idx, p in enumerate(_PAPER_STATE["open_positions"]) if p["id"] == position_id),
        None,
    )
    if target_idx is None:
        raise ValueError(f"Open paper position '{position_id}' not found.")

    pos = _PAPER_STATE["open_positions"].pop(target_idx)
    px = float(exit_price) if exit_price is not None and exit_price > 0 else _fetch_live_quote(
        pos["ticker"], float(pos["live_price"]), demo=demo
    )
    closed = _finalize_paper_close(pos, px, "MANUAL CLOSE")
    return {"closed": closed, "portfolio": get_paper_portfolio(refresh_prices=False, demo=demo)}


def reset_paper_portfolio(starting_capital: float = 100_000.0) -> dict[str, Any]:
    """Reset the simulated paper trading account."""
    _PAPER_STATE["starting_capital"] = max(1000.0, float(starting_capital))
    _PAPER_STATE["realized_pnl"] = 0.0
    _PAPER_STATE["open_positions"] = []
    _PAPER_STATE["closed_trades"] = []
    _PAPER_STATE["next_seq"] = 1
    return get_paper_portfolio(refresh_prices=False, demo=True)
