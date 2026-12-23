"""FastAPI backend serving the Quant Terminal UI, intraday/daily analysis, and live multi-market scanner."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hmac
import os
from pathlib import Path
import secrets
import threading
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import yfinance as yf

from brokers import (
    close_paper_position,
    coindcx_get_balances,
    execute_fno_order,
    execute_quant_order,
    fetch_coindcx_candles,
    get_broker_status,
    get_execution_log,
    get_paper_portfolio,
    reset_paper_portfolio,
    update_broker_credentials,
    zerodha_fetch_nfo_contracts,
)
from fno_engine import build_fno_strategies
from predictor import default_period_for_interval, fetch_recent_quote, normalize_interval
from quant_engine import (
    TERMINAL_MARKETS,
    _infer_market_and_name,
    analyze_ticker,
    fetch_global_earth_pulse,
    fetch_sector_news,
)

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"

app = FastAPI(title="Antigravity Quant Terminal", version="2.2.0")

# Dynamic TTL cache: 30s for live intraday charts, 180s for daily charts.
_ANALYSIS_CACHE: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}
_ANALYSIS_LOCK = threading.Lock()
_ANALYSIS_INFLIGHT: dict[tuple[Any, ...], threading.Event] = {}
_SCAN_CACHE: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}
_SCAN_LOCK = threading.Lock()
_SCAN_INFLIGHT: dict[tuple[Any, ...], threading.Event] = {}
_NEWS_CACHE: dict[tuple[str, bool], tuple[float, dict[str, Any]]] = {}
_NEWS_TTL_SEC = 45.0
_EARTH_CACHE: dict[tuple[str, bool], tuple[float, dict[str, Any]]] = {}
_EARTH_TTL_SEC = 45.0
_STRIP_CACHE: tuple[float, list[dict[str, Any]]] | None = None
_STRIP_TTL_SEC = 60.0
_ACTIVE_SESSIONS: dict[str, float] = {}
_SESSION_TTL_SEC = 12 * 3600.0


def _configured_password() -> str:
    return os.getenv("APP_PASSWORD", "").strip()


def _is_cloud_env() -> bool:
    return bool(os.getenv("RENDER") or os.getenv("RAILWAY_ENVIRONMENT"))


def _extract_session_token(request: Request) -> str:
    header_tok = request.headers.get("X-Terminal-Token", "").strip()
    if header_tok:
        return header_tok
    return request.cookies.get("terminal_session", "").strip()


def _is_authenticated(request: Request) -> bool:
    pw = _configured_password()
    if not pw:
        return True
    tok = _extract_session_token(request)
    if not tok or tok not in _ACTIVE_SESSIONS:
        return False
    if time.time() > _ACTIVE_SESSIONS[tok]:
        _ACTIVE_SESSIONS.pop(tok, None)
        return False
    return True


def _require_terminal_auth(request: Request, is_live_broker: bool = False) -> None:
    pw = _configured_password()
    if _is_cloud_env() and not pw and is_live_broker:
        raise HTTPException(
            status_code=403,
            detail="Set APP_PASSWORD in cloud Environment Variables before storing or using live broker keys.",
        )
    if pw and not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Terminal locked. Unlock with APP_PASSWORD first.")


class AuthLoginRequest(BaseModel):
    password: str


@app.get("/api/auth/status")
def auth_status(request: Request) -> dict[str, Any]:
    pw = _configured_password()
    return {
        "password_required": bool(pw),
        "authenticated": _is_authenticated(request),
        "cloud_env": _is_cloud_env(),
        "live_broker_allowed": bool(pw) or (not _is_cloud_env()),
    }


@app.post("/api/auth/login")
def auth_login(req: AuthLoginRequest, response: Response) -> dict[str, Any]:
    pw = _configured_password()
    if not pw:
        return {"authenticated": True, "password_required": False}
    if not hmac.compare_digest(req.password.encode("utf-8"), pw.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Invalid terminal password.")
    token = secrets.token_urlsafe(32)
    _ACTIVE_SESSIONS[token] = time.time() + _SESSION_TTL_SEC
    response.set_cookie(
        key="terminal_session",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=int(_SESSION_TTL_SEC),
    )
    return {"authenticated": True, "password_required": True, "token": token}


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response) -> dict[str, bool]:
    tok = _extract_session_token(request)
    if tok:
        _ACTIVE_SESSIONS.pop(tok, None)
    response.delete_cookie("terminal_session")
    return {"ok": True}

STRIP_TICKERS = [
    ("^NSEI", "NIFTY 50", "INDIA"),
    ("RELIANCE.NS", "RELIANCE", "INDIA"),
    ("^GSPC", "S&P 500", "GLOBAL"),
    ("NVDA", "NVDA", "GLOBAL"),
    ("AAPL", "AAPL", "GLOBAL"),
    ("GC=F", "GOLD", "METALS"),
    ("SI=F", "SILVER", "METALS"),
    ("USDINR=X", "USD/INR", "FOREX"),
    ("EURUSD=X", "EUR/USD", "FOREX"),
    ("BTC-USD", "BTC", "CRYPTO"),
    ("ETH-USD", "ETH", "CRYPTO"),
]


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/markets")
def get_markets() -> dict[str, Any]:
    return {"markets": TERMINAL_MARKETS}


def _cache_ttl_for_interval(interval: str) -> float:
    return 30.0 if interval in {"1m", "3m", "5m", "15m", "1h"} else 180.0


def _get_or_analyze(
    ticker: str,
    market: str | None = None,
    horizon: int = 1,
    interval: str = "1d",
    period: str | None = None,
    slippage_bps: float | None = None,
    capital: float | None = None,
    risk_pct: float = 1.0,
    strategy: str = "AUTO_BEST",
    fast_mode: bool = False,
    refresh: bool = False,
    demo: bool = False,
) -> dict[str, Any]:
    clean_ticker = ticker.strip().upper()
    norm_interval = normalize_interval(interval)
    eff_period = period or default_period_for_interval(norm_interval)
    norm_strat = strategy.strip().upper()
    cache_key = (
        clean_ticker,
        (market or "").upper(),
        horizon,
        norm_interval,
        eff_period,
        slippage_bps,
        capital,
        round(risk_pct, 2),
        norm_strat,
        fast_mode,
        demo,
    )
    now = time.time()
    ttl = _cache_ttl_for_interval(norm_interval)

    ev: threading.Event | None = None
    is_owner = False
    while True:
        with _ANALYSIS_LOCK:
            if not refresh and cache_key in _ANALYSIS_CACHE:
                cached_at, payload = _ANALYSIS_CACHE[cache_key]
                if now - cached_at < ttl:
                    return payload
            inflight = _ANALYSIS_INFLIGHT.get(cache_key)
            if inflight is not None and not refresh:
                ev = inflight
                is_owner = False
            else:
                ev = threading.Event()
                _ANALYSIS_INFLIGHT[cache_key] = ev
                is_owner = True
                break
        if not is_owner and ev is not None:
            ev.wait(timeout=30.0)
            now = time.time()
            with _ANALYSIS_LOCK:
                if cache_key in _ANALYSIS_CACHE:
                    cached_at, payload = _ANALYSIS_CACHE[cache_key]
                    if now - cached_at < ttl:
                        return payload
            # Fallback to owning a fresh attempt if waiter timed out or owner failed
            refresh = False

    try:
        payload = analyze_ticker(
            ticker=clean_ticker,
            market=market,
            horizon=horizon,
            period=eff_period,
            interval=norm_interval,
            slippage_bps=slippage_bps,
            capital=capital,
            risk_pct=risk_pct,
            strategy=norm_strat,
            fast_mode=fast_mode,
            demo=demo,
        )
        with _ANALYSIS_LOCK:
            _ANALYSIS_CACHE[cache_key] = (time.time(), payload)
        return payload
    finally:
        with _ANALYSIS_LOCK:
            cur = _ANALYSIS_INFLIGHT.get(cache_key)
            if cur is ev:
                _ANALYSIS_INFLIGHT.pop(cache_key, None)
        if ev is not None:
            ev.set()


@app.get("/api/analyze")
def analyze(
    ticker: str = Query(..., min_length=1, max_length=24),
    market: str | None = Query(default=None),
    horizon: int = Query(default=1, ge=1, le=20),
    interval: str = Query(default="1d"),
    period: str | None = Query(default=None),
    slippage_bps: float | None = Query(default=None, ge=0.0, le=100.0),
    capital: float | None = Query(default=None, gt=0.0),
    risk_pct: float = Query(default=1.0, ge=0.25, le=5.0),
    strategy: str = Query(default="AUTO_BEST"),
    refresh: bool = Query(default=False),
    demo: bool = Query(default=False),
) -> dict[str, Any]:
    clean_ticker = ticker.strip().upper()
    try:
        return _get_or_analyze(
            ticker=clean_ticker,
            market=market,
            horizon=horizon,
            interval=interval,
            period=period,
            slippage_bps=slippage_bps,
            capital=capital,
            risk_pct=risk_pct,
            strategy=strategy,
            refresh=refresh,
            demo=demo,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Failed to analyze {clean_ticker}: {exc}") from exc


@app.get("/api/news")
def get_sector_news(
    sector: str = Query(default="ALL"),
    refresh: bool = Query(default=False),
    demo: bool = Query(default=False),
) -> dict[str, Any]:
    norm_sec = sector.strip().upper()
    key = (norm_sec, demo)
    now = time.time()
    if not refresh and key in _NEWS_CACHE:
        cached_at, payload = _NEWS_CACHE[key]
        if now - cached_at < _NEWS_TTL_SEC:
            return payload

    try:
        payload = fetch_sector_news(sector=norm_sec, demo=demo)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Failed to fetch sector news: {exc}") from exc

    _NEWS_CACHE[key] = (now, payload)
    return payload


def _resolve_scan_targets(market: str, tickers: str | None, full: bool = False) -> list[tuple[str, str, str]]:
    if tickers:
        targets: list[tuple[str, str, str]] = []
        for raw in tickers.split(","):
            sym = raw.strip().upper()
            if not sym:
                continue
            inferred_mkt, _ = _infer_market_and_name(sym, None if market.upper() == "ALL" else market)
            targets.append((sym, inferred_mkt, "Custom"))
        return targets

    mkt_upper = market.strip().upper()
    if mkt_upper == "COMMODITIES":
        mkt_upper = "METALS"

    if mkt_upper == "ALL":
        groups = ["INDIA", "GLOBAL", "CRYPTO", "METALS", "FOREX"]
        targets = []
        limit = None if full else 3
        for grp in groups:
            for item in TERMINAL_MARKETS[grp][:limit]:
                targets.append((item["ticker"], grp, item.get("sector", "")))
        return targets

    if mkt_upper == "NIFTY50":
        limit = None if full else 15
        return [(item["ticker"], "INDIA", item.get("sector", "")) for item in TERMINAL_MARKETS["NIFTY50"][:limit]]

    if mkt_upper in TERMINAL_MARKETS:
        return [(item["ticker"], mkt_upper, item.get("sector", "")) for item in TERMINAL_MARKETS[mkt_upper]]

    raise ValueError(f"Unknown market '{market}'. Use ALL, INDIA, NIFTY50, GLOBAL, CRYPTO, FOREX, METALS, or COMMODITIES.")


@app.get("/api/scan")
def scan_markets(
    market: str = Query(default="ALL"),
    tickers: str | None = Query(default=None, max_length=400),
    horizon: int = Query(default=1, ge=1, le=20),
    interval: str = Query(default="1d"),
    period: str | None = Query(default=None),
    slippage_bps: float | None = Query(default=None, ge=0.0, le=100.0),
    strategy: str = Query(default="AUTO_BEST"),
    full: bool = Query(default=False),
    only_actionable: bool = Query(default=False),
    only_profitable_strategy: bool = Query(default=False),
    refresh: bool = Query(default=False),
    demo: bool = Query(default=False),
) -> dict[str, Any]:
    try:
        norm_interval = normalize_interval(interval)
        targets = _resolve_scan_targets(market, tickers, full=full)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not targets:
        raise HTTPException(status_code=400, detail="No valid tickers provided to scan.")

    scan_key = (
        market.strip().upper(),
        (tickers or "").upper(),
        horizon,
        norm_interval,
        period,
        slippage_bps,
        strategy.strip().upper(),
        full,
        only_actionable,
        only_profitable_strategy,
        demo,
    )
    now = time.time()
    ttl = _cache_ttl_for_interval(norm_interval)
    scan_ev: threading.Event | None = None
    is_scan_owner = False
    while True:
        with _SCAN_LOCK:
            if not refresh and scan_key in _SCAN_CACHE:
                cached_at, cached_payload = _SCAN_CACHE[scan_key]
                if now - cached_at < ttl:
                    return cached_payload
            inflight = _SCAN_INFLIGHT.get(scan_key)
            if inflight is not None and not refresh:
                scan_ev = inflight
                is_scan_owner = False
            else:
                scan_ev = threading.Event()
                _SCAN_INFLIGHT[scan_key] = scan_ev
                is_scan_owner = True
                break
        if not is_scan_owner and scan_ev is not None:
            scan_ev.wait(timeout=45.0)
            now = time.time()
            with _SCAN_LOCK:
                if scan_key in _SCAN_CACHE:
                    cached_at, cached_payload = _SCAN_CACHE[scan_key]
                    if now - cached_at < ttl:
                        return cached_payload
            refresh = False

    def _scan_one(entry: tuple[str, str, str]) -> tuple[dict[str, Any] | None, dict[str, str] | None]:
        sym, mkt, sector = entry
        try:
            data = _get_or_analyze(
                ticker=sym,
                market=mkt,
                horizon=horizon,
                interval=norm_interval,
                period=period,
                slippage_bps=slippage_bps,
                strategy=strategy,
                fast_mode=True,
                refresh=refresh,
                demo=demo,
            )
            pred = data["prediction"]
            bt = data["backtest_5y"]
            news = data["news"]
            tp = data["trade_plan"]

            strat_trades = int(bt.get("strategy_trades", 0) or 0)
            strat_pf = float(bt.get("profit_factor", 0.0) or 0.0)
            ls_ret = float(bt.get("strategy_cum_ret_pct", 0.0) or 0.0)
            lf_ret = float(bt.get("long_flat_cum_ret_pct", 0.0) or 0.0)
            oos_win = float(bt.get("win_pct", 0.0) or 0.0)
            strategy_successful = bool(
                (strat_trades >= 3 and strat_pf >= 1.08 and (ls_ret > 0.0 or lf_ret > 0.0))
                or (strat_trades < 3 and strat_pf >= 1.0 and oos_win >= 50.0)
            )

            return (
                {
                    "ticker": data["ticker"],
                    "name": data["name"],
                    "market": data["market"],
                    "sector": sector,
                    "strategy": tp["strategy"],
                    "selected_strategy": tp.get("selected_strategy", tp["strategy"]),
                    "auto_selected": tp.get("auto_selected", False),
                    "as_of_date": data["as_of_date"],
                    "last_close": data["last_close"],
                    "daily_change_pct": data["daily_change_pct"],
                    "direction": pred["direction"],
                    "side": tp["side"],
                    "predicted_win_pct": pred["predicted_win_pct"],
                    "expected_move_pct": pred["expected_move_pct"],
                    "target_price": pred["target_price"],
                    "oos_win_pct": bt["win_pct"],
                    "high_conf_win_pct": bt["high_conf_win_pct"],
                    "net_oos_ret_pct": bt["strategy_cum_ret_pct"],
                    "long_flat_ret_pct": bt["long_flat_cum_ret_pct"],
                    "oos_trades": bt["oos_trades"],
                    "strategy_win_pct": bt.get("strategy_win_pct"),
                    "strategy_trades": strat_trades,
                    "profit_factor": strat_pf,
                    "payoff_ratio": bt.get("payoff_ratio", 0.0),
                    "sharpe_ratio": bt["sharpe_ratio"],
                    "max_drawdown_pct": bt["max_drawdown_pct"],
                    "active_signal": bt.get("active_signal", "FLAT"),
                    "strategy_successful": strategy_successful,
                    "news_condition": news["condition"],
                    "combined_stance": data["combined_stance"],
                    "trade_decision": tp["decision"],
                    "trade_score": tp["score"],
                    "passed_checks": tp["passed_checks"],
                    "total_checks": tp["total_checks"],
                    "headline": tp["headline"],
                    "trailing_rule": tp["trailing_rule"],
                    "reasons": tp["reasons"],
                    "entry_price": tp["entry_price"],
                    "stop_loss": tp["stop_loss"],
                    "take_profit_1": tp["take_profit_1"],
                    "take_profit_2": tp["take_profit_2"],
                    "stop_distance_pct": tp["stop_distance_pct"],
                    "target_1_pct": tp["target_1_pct"],
                    "target_2_pct": tp["target_2_pct"],
                    "risk_reward_1": tp["risk_reward_1"],
                    "risk_reward_2": tp["risk_reward_2"],
                },
                None,
            )
        except Exception as exc:  # noqa: BLE001
            return None, {"ticker": sym, "error": str(exc)}

    try:
        t0 = time.perf_counter()
        items: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []
        with ThreadPoolExecutor(max_workers=5) as pool:
            for row, err in pool.map(_scan_one, targets):
                if row is not None:
                    items.append(row)
                elif err is not None:
                    errors.append(err)

        total_scanned = len(items)
        actionable_count = sum(1 for r in items if not r["trade_decision"].startswith("NO TRADE"))
        strategy_working_count = sum(1 for r in items if r["strategy_successful"])
        trade_ready_count = sum(
            1 for r in items if (not r["trade_decision"].startswith("NO TRADE")) and r["strategy_successful"]
        )

        if only_actionable:
            items = [r for r in items if not r["trade_decision"].startswith("NO TRADE")]
        if only_profitable_strategy:
            items = [r for r in items if r["strategy_successful"]]

        # Sort trade-ready (actionable + strategy working) first, then actionable, strategy working, PF, confidence
        items.sort(
            key=lambda r: (
                1 if ((not r["trade_decision"].startswith("NO TRADE")) and r["strategy_successful"]) else 0,
                0 if r["trade_decision"].startswith("NO TRADE") else 1,
                1 if r["strategy_successful"] else 0,
                r["profit_factor"],
                r["predicted_win_pct"],
            ),
            reverse=True,
        )
        payload = {
            "market": market.strip().upper(),
            "strategy": strategy.strip().upper(),
            "horizon_days": horizon,
            "interval": norm_interval,
            "demo": demo,
            "scanned_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "scan_duration_sec": round(time.perf_counter() - t0, 2),
            "total_scanned": total_scanned,
            "actionable_count": actionable_count,
            "strategy_working_count": strategy_working_count,
            "trade_ready_count": trade_ready_count,
            "count": len(items),
            "items": items,
            "errors": errors,
        }
        with _SCAN_LOCK:
            _SCAN_CACHE[scan_key] = (time.time(), payload)
        return payload
    finally:
        with _SCAN_LOCK:
            cur = _SCAN_INFLIGHT.get(scan_key)
            if cur is scan_ev:
                _SCAN_INFLIGHT.pop(scan_key, None)
        if scan_ev is not None:
            scan_ev.set()


def _fetch_strip_item(item: tuple[str, str, str]) -> dict[str, Any] | None:
    ticker, label, market = item
    try:
        quote_data = fetch_recent_quote(ticker)
        if quote_data is None:
            return None
        last_px, chg_pct = quote_data
        return {
            "ticker": ticker,
            "label": label,
            "market": market,
            "price": round(last_px, 4 if last_px < 10 else 2),
            "change_pct": round(chg_pct, 2),
        }
    except Exception:
        return None


@app.get("/api/ticker-strip")
def ticker_strip(demo: bool = Query(default=False)) -> dict[str, Any]:
    global _STRIP_CACHE  # noqa: PLW0603
    if demo:
        demo_items = [
            {"ticker": t, "label": lbl, "market": mkt, "price": 100.0 + idx * 50.0, "change_pct": round((-1) ** idx * (0.45 + idx * 0.2), 2)}
            for idx, (t, lbl, mkt) in enumerate(STRIP_TICKERS)
        ]
        return {"items": demo_items}

    now = time.time()
    if _STRIP_CACHE is not None and (now - _STRIP_CACHE[0]) < _STRIP_TTL_SEC:
        return {"items": _STRIP_CACHE[1]}

    with ThreadPoolExecutor(max_workers=4) as pool:
        fetched = [item for item in pool.map(_fetch_strip_item, STRIP_TICKERS) if item is not None]

    if fetched:
        _STRIP_CACHE = (now, fetched)
        return {"items": fetched}
    if _STRIP_CACHE is not None:
        return {"items": _STRIP_CACHE[1]}
    return {"items": []}


class BrokerCredsRequest(BaseModel):
    coindcx_api_key: str | None = None
    coindcx_api_secret: str | None = None
    zerodha_api_key: str | None = None
    zerodha_api_secret: str | None = None
    zerodha_access_token: str | None = None
    zerodha_request_token: str | None = None


class ExecuteOrderRequest(BaseModel):
    broker: str = Field(default="PAPER")
    ticker: str
    side: str
    quantity: float = Field(gt=0.0)
    strategy: str = Field(default="AUTO_BEST")
    entry_price: float = Field(gt=0.0)
    stop_loss: float = Field(gt=0.0)
    take_profit: float = Field(gt=0.0)
    risk_pct: float = Field(default=1.0, ge=0.25, le=5.0)
    tradingsymbol: str | None = None
    exchange: str = Field(default="NSE")
    product: str = Field(default="MIS")
    order_type: str = Field(default="MARKET")
    coindcx_quote: str = Field(default="USDT")
    confirm_live: bool = False
    demo: bool = False


@app.get("/api/brokers/status")
def broker_status() -> dict[str, Any]:
    return get_broker_status()


@app.post("/api/brokers/credentials")
def set_broker_credentials(req: BrokerCredsRequest, request: Request) -> dict[str, Any]:
    _require_terminal_auth(request, is_live_broker=True)
    try:
        return update_broker_credentials(
            coindcx_api_key=req.coindcx_api_key,
            coindcx_api_secret=req.coindcx_api_secret,
            zerodha_api_key=req.zerodha_api_key,
            zerodha_api_secret=req.zerodha_api_secret,
            zerodha_access_token=req.zerodha_access_token,
            zerodha_request_token=req.zerodha_request_token,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/brokers/coindcx/balances")
def coindcx_balances(request: Request) -> dict[str, Any]:
    _require_terminal_auth(request, is_live_broker=True)
    try:
        balances = coindcx_get_balances()
        return {"connected": True, "count": len(balances), "balances": balances}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"CoinDCX balance error: {exc}") from exc


@app.get("/api/brokers/coindcx/candles")
def coindcx_candles(
    pair: str = Query(default="B-BTC_USDT"),
    interval: str = Query(default="15m"),
    limit: int = Query(default=100, ge=10, le=500),
) -> dict[str, Any]:
    try:
        candles = fetch_coindcx_candles(pair=pair, interval=interval, limit=limit)
        return {"pair": pair, "interval": interval, "count": len(candles), "candles": candles[:50]}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"CoinDCX feed error: {exc}") from exc


@app.get("/api/brokers/zerodha/nfo-contracts")
def zerodha_nfo_contracts(
    request: Request,
    underlying: str = Query(default="NIFTY"),
    limit: int = Query(default=25, ge=5, le=100),
) -> dict[str, Any]:
    _require_terminal_auth(request, is_live_broker=True)
    try:
        contracts = zerodha_fetch_nfo_contracts(underlying=underlying, limit=limit)
        return {"underlying": underlying.upper(), "count": len(contracts), "contracts": contracts}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Zerodha NFO lookup error: {exc}") from exc


@app.post("/api/execute")
def execute_order(req: ExecuteOrderRequest, request: Request) -> dict[str, Any]:
    is_live = req.broker.strip().upper() != "PAPER"
    _require_terminal_auth(request, is_live_broker=is_live)
    try:
        ticket = execute_quant_order(
            broker=req.broker,
            ticker=req.ticker,
            side=req.side,
            quantity=req.quantity,
            strategy_name=req.strategy,
            entry_price=req.entry_price,
            stop_loss=req.stop_loss,
            take_profit=req.take_profit,
            risk_pct=req.risk_pct,
            tradingsymbol=req.tradingsymbol,
            exchange=req.exchange,
            product=req.product,
            order_type=req.order_type,
            coindcx_quote=req.coindcx_quote,
            confirm_live=req.confirm_live,
            demo=req.demo,
        )
        return {"ok": True, "ticket": ticket}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Broker execution failed: {exc}") from exc


class ExecuteFnoRequest(BaseModel):
    broker: str = Field(default="PAPER")
    ticker: str
    market: str | None = None
    fno_strategy_id: str
    expiry_days: int = Field(default=7, ge=1, le=90)
    lots: int = Field(default=1, ge=1, le=50)
    interval: str = Field(default="1d")
    strategy: str = Field(default="AUTO_BEST")
    exchange: str | None = None
    product: str = Field(default="NRML")
    order_type: str = Field(default="MARKET")
    confirm_live: bool = False
    demo: bool = False


@app.get("/api/fno/strategies")
def fno_strategies(
    ticker: str = Query(..., min_length=1, max_length=24),
    market: str | None = Query(default=None),
    expiry_days: int = Query(default=7, ge=1, le=90),
    lots: int = Query(default=1, ge=1, le=50),
    interval: str = Query(default="1d"),
    strategy: str = Query(default="AUTO_BEST"),
    refresh: bool = Query(default=False),
    demo: bool = Query(default=False),
) -> dict[str, Any]:
    clean_ticker = ticker.strip().upper()
    try:
        # Always compute F&O IV & Greeks on daily bars for consistent institutional pricing
        analysis = _get_or_analyze(
            ticker=clean_ticker,
            market=market,
            horizon=1,
            interval="1d",
            strategy=strategy,
            fast_mode=True,
            refresh=refresh,
            demo=demo,
        )
        analysis = dict(analysis)
        if not demo:
            live_q = fetch_recent_quote(clean_ticker)
            if live_q is not None and live_q[0] > 0:
                analysis["last_close"] = float(live_q[0])
        return build_fno_strategies(analysis, expiry_days=expiry_days, lots=lots)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"F&O calculation failed for {clean_ticker}: {exc}") from exc


@app.post("/api/fno/execute")
def fno_execute(req: ExecuteFnoRequest, request: Request) -> dict[str, Any]:
    is_live = req.broker.strip().upper() != "PAPER"
    _require_terminal_auth(request, is_live_broker=is_live)
    try:
        clean_ticker = req.ticker.strip().upper()
        analysis = _get_or_analyze(
            ticker=clean_ticker,
            market=req.market,
            horizon=1,
            interval="1d",
            strategy=req.strategy,
            fast_mode=True,
            demo=req.demo,
        )
        analysis = dict(analysis)
        if not req.demo:
            live_q = fetch_recent_quote(clean_ticker)
            if live_q is not None and live_q[0] > 0:
                analysis["last_close"] = float(live_q[0])
        fno_payload = build_fno_strategies(analysis, expiry_days=req.expiry_days, lots=req.lots)
        ticket = execute_fno_order(
            broker=req.broker,
            fno_payload=fno_payload,
            fno_strategy_id=req.fno_strategy_id,
            exchange=req.exchange,
            product=req.product,
            order_type=req.order_type,
            confirm_live=req.confirm_live,
        )
        return {"ok": True, "ticket": ticket}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"F&O execution failed: {exc}") from exc


@app.get("/api/executions")
def list_executions(request: Request) -> dict[str, Any]:
    _require_terminal_auth(request, is_live_broker=False)
    return {"items": get_execution_log()}


class PaperCloseRequest(BaseModel):
    position_id: str
    exit_price: float | None = Field(default=None, gt=0.0)
    demo: bool = False


class PaperResetRequest(BaseModel):
    starting_capital: float = Field(default=100_000.0, ge=1000.0)


@app.get("/api/paper/portfolio")
def paper_portfolio(
    request: Request,
    refresh: bool = Query(default=True),
    demo: bool = Query(default=False),
) -> dict[str, Any]:
    _require_terminal_auth(request, is_live_broker=False)
    return get_paper_portfolio(refresh_prices=refresh, demo=demo)


@app.post("/api/paper/close")
def paper_close(req: PaperCloseRequest, request: Request) -> dict[str, Any]:
    _require_terminal_auth(request, is_live_broker=False)
    try:
        return close_paper_position(position_id=req.position_id, exit_price=req.exit_price, demo=req.demo)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/paper/reset")
def paper_reset(req: PaperResetRequest, request: Request) -> dict[str, Any]:
    _require_terminal_auth(request, is_live_broker=False)
    return reset_paper_portfolio(starting_capital=req.starting_capital)


@app.get("/api/global-earth")
def global_earth(
    country: str = Query(default="INDIA"),
    refresh: bool = Query(default=False),
    demo: bool = Query(default=False),
) -> dict[str, Any]:
    key = (country.strip().upper(), demo)
    now = time.time()
    if not refresh and key in _EARTH_CACHE:
        cached_at, payload = _EARTH_CACHE[key]
        if now - cached_at < _EARTH_TTL_SEC:
            return payload
    payload = fetch_global_earth_pulse(country_id=country, demo=demo)
    _EARTH_CACHE[key] = (now, payload)
    return payload


if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(str(WEB_DIR / "index.html"))
