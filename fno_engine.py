"""Black-Scholes-Merton F&O Pricing, Greeks, Strategy Builder & Payoff Engine.

Supports both Indian (NSE NFO / BSE BFO / CDS) and Global (CBOE / CME / Crypto / Commodities)
derivatives with realistic lot sizes, strike rounding, expiry P&L curves, and live MTM repricing.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from typing import Any

import numpy as np


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def bs_option_greeks(
    spot: float,
    strike: float,
    t_years: float,
    rate: float,
    sigma: float,
    opt_type: str,
) -> dict[str, float]:
    """Compute theoretical European option price and Greeks via Black-Scholes-Merton."""
    s = max(1e-6, float(spot))
    k = max(1e-6, float(strike))
    t = max(1.0 / 3650.0, float(t_years))
    vol = max(0.05, min(3.0, float(sigma)))
    r = float(rate)
    is_call = opt_type.upper() == "CE"

    sqrt_t = math.sqrt(t)
    d1 = (math.log(s / k) + (r + 0.5 * vol * vol) * t) / (vol * sqrt_t)
    d2 = d1 - vol * sqrt_t
    disc = math.exp(-r * t)

    if is_call:
        price = s * _norm_cdf(d1) - k * disc * _norm_cdf(d2)
        delta = _norm_cdf(d1)
        theta_annual = -(s * _norm_pdf(d1) * vol) / (2.0 * sqrt_t) - r * k * disc * _norm_cdf(d2)
    else:
        price = k * disc * _norm_cdf(-d2) - s * _norm_cdf(-d1)
        delta = _norm_cdf(d1) - 1.0
        theta_annual = -(s * _norm_pdf(d1) * vol) / (2.0 * sqrt_t) + r * k * disc * _norm_cdf(-d2)

    gamma = _norm_pdf(d1) / (s * vol * sqrt_t)
    vega_per_1pct = (s * _norm_pdf(d1) * sqrt_t) / 100.0
    theta_daily = theta_annual / 365.0

    # Ensure finite, non-negative option price
    safe_price = max(0.01 if s >= 10 else 0.0005, float(price))
    return {
        "price": round(safe_price, 4 if s < 10 else 2),
        "delta": round(float(delta), 3),
        "gamma": round(float(gamma), 6),
        "theta_daily": round(float(theta_daily), 4 if s < 10 else 2),
        "vega": round(float(vega_per_1pct), 4 if s < 10 else 2),
    }


def _round_strike(price: float, step: float) -> float:
    if step <= 0:
        return round(price, 2)
    rounded = round(price / step) * step
    return round(rounded, 4 if step < 0.1 else (2 if step < 1 else 0))


def _auto_strike_step(spot: float) -> float:
    if spot >= 20_000:
        return 100.0
    if spot >= 5_000:
        return 50.0
    if spot >= 1_000:
        return 20.0
    if spot >= 250:
        return 10.0
    if spot >= 50:
        return 5.0
    if spot >= 10:
        return 1.0
    if spot >= 2:
        return 0.25
    if spot >= 0.3:
        return 0.02
    if spot >= 0.05:
        return 0.005
    return max(0.0001, round(spot * 0.05, 5))


def _expiry_code(expiry_days: int) -> str:
    dt = datetime.now(timezone.utc) + timedelta(days=max(1, int(expiry_days)))
    return dt.strftime("%d%b%y").upper()


def _base_root_symbol(ticker: str) -> str:
    up = ticker.strip().upper()
    special = {
        "^NSEI": "NIFTY",
        "^NSEBANK": "BANKNIFTY",
        "^BSESN": "SENSEX",
        "^GSPC": "SPX",
        "^IXIC": "NDX",
        "^DJI": "DJX",
        "GC=F": "GOLD",
        "SI=F": "SILVER",
        "CL=F": "CRUDE",
        "BZ=F": "BRENT",
        "NG=F": "NATGAS",
        "HG=F": "COPPER",
        "USDINR=X": "USDINR",
        "EURUSD=X": "EURUSD",
        "GBPUSD=X": "GBPUSD",
        "USDJPY=X": "USDJPY",
    }
    if up in special:
        return special[up]
    if up.endswith(".NS") or up.endswith(".BO"):
        return up[:-3]
    if up.endswith("-USD"):
        return up[:-4]
    if up.endswith("=X"):
        return up[:-2]
    return up.replace("^", "").replace("=", "")


_INDIA_LOT_SIZES: dict[str, tuple[int, float, str]] = {
    "^NSEI": (75, 50.0, "NFO"),
    "^NSEBANK": (30, 100.0, "NFO"),
    "^BSESN": (20, 100.0, "BFO"),
    "RELIANCE.NS": (500, 20.0, "NFO"),
    "TCS.NS": (175, 50.0, "NFO"),
    "HDFCBANK.NS": (550, 20.0, "NFO"),
    "INFY.NS": (400, 20.0, "NFO"),
    "ICICIBANK.NS": (700, 20.0, "NFO"),
    "SBIN.NS": (750, 10.0, "NFO"),
    "LT.NS": (150, 50.0, "NFO"),
    "HAL.NS": (150, 50.0, "NFO"),
    "SUZLON.NS": (1000, 2.0, "NFO"),
}


def get_fno_contract_spec(ticker: str, market: str, spot: float) -> dict[str, Any]:
    """Return exchange, lot size, strike step, currency, risk-free rate, and contract root."""
    up = ticker.strip().upper()
    mkt = (market or "GLOBAL").strip().upper()
    root = _base_root_symbol(up)

    if up in _INDIA_LOT_SIZES:
        lot_size, step, exch = _INDIA_LOT_SIZES[up]
        return {
            "root": root,
            "exchange": exch,
            "region": "INDIA",
            "lot_size": lot_size,
            "strike_step": step,
            "currency": "₹",
            "risk_free_rate": 0.068,
            "margin_pct": 0.14 if up.startswith("^") else 0.20,
        }

    if mkt == "INDIA" or up.endswith(".NS") or up.endswith(".BO"):
        step = _auto_strike_step(spot)
        if up == "GOLDBEES.NS" or up == "SILVERBEES.NS":
            return {
                "root": root,
                "exchange": "MCX / NSE",
                "region": "INDIA",
                "lot_size": 100,
                "strike_step": max(1.0, step),
                "currency": "₹",
                "risk_free_rate": 0.068,
                "margin_pct": 0.15,
            }
        return {
            "root": root,
            "exchange": "NFO",
            "region": "INDIA",
            "lot_size": 250,
            "strike_step": step,
            "currency": "₹",
            "risk_free_rate": 0.068,
            "margin_pct": 0.20,
        }

    if mkt == "CRYPTO" or up.endswith("-USD"):
        if spot >= 20_000:
            lot_size, step = 0.1, 500.0
        elif spot >= 1_000:
            lot_size, step = 1, 50.0
        elif spot >= 100:
            lot_size, step = 2, 5.0
        elif spot >= 10:
            lot_size, step = 10, 2.0
        else:
            lot_size, step = 100, _auto_strike_step(spot)
        return {
            "root": root,
            "exchange": "CRYPTO_FNO",
            "region": "GLOBAL",
            "lot_size": lot_size,
            "strike_step": step,
            "currency": "$",
            "risk_free_rate": 0.045,
            "margin_pct": 0.15,
        }

    if mkt == "FOREX" or up.endswith("=X"):
        is_inr = "INR" in up
        return {
            "root": root,
            "exchange": "NSE CDS" if is_inr else "CME FX",
            "region": "INDIA" if is_inr else "GLOBAL",
            "lot_size": 1000,
            "strike_step": 0.25 if is_inr else 0.005,
            "currency": "₹" if is_inr else "$",
            "risk_free_rate": 0.068 if is_inr else 0.045,
            "margin_pct": 0.05,
        }

    if mkt == "METALS" or up in {"GC=F", "SI=F", "CL=F", "BZ=F", "NG=F", "HG=F"}:
        return {
            "root": root,
            "exchange": "COMEX / MCX",
            "region": "GLOBAL",
            "lot_size": 10 if spot >= 1000 else 100,
            "strike_step": _auto_strike_step(spot),
            "currency": "$",
            "risk_free_rate": 0.045,
            "margin_pct": 0.12,
        }

    # Global Stocks & Indices (CBOE / CME standard 100-share option contract)
    return {
        "root": root,
        "exchange": "CBOE / CME",
        "region": "GLOBAL",
        "lot_size": 100 if not up.startswith("^") else 10,
        "strike_step": _auto_strike_step(spot),
        "currency": "$",
        "risk_free_rate": 0.045,
        "margin_pct": 0.20 if not up.startswith("^") else 0.12,
    }


def _leg_expiry_pnl(leg: dict[str, Any], s_exp: float) -> float:
    sign = 1.0 if leg["side"] == "BUY" else -1.0
    qty = float(leg["qty"])
    entry = float(leg["premium"])
    otype = leg["opt_type"]
    strike = float(leg["strike"])
    if otype == "FUT":
        return sign * (s_exp - entry) * qty
    if otype == "CE":
        intrinsic = max(0.0, s_exp - strike)
    else:
        intrinsic = max(0.0, strike - s_exp)
    return sign * (intrinsic - entry) * qty


def _compute_breakevens(payoff_curve: list[dict[str, float]]) -> list[float]:
    bes: list[float] = []
    for i in range(1, len(payoff_curve)):
        p0 = payoff_curve[i - 1]
        p1 = payoff_curve[i]
        y0, y1 = p0["pnl"], p1["pnl"]
        if (y0 <= 0 < y1) or (y0 >= 0 > y1):
            frac = abs(y0) / max(1e-9, abs(y1 - y0))
            be = p0["spot"] + frac * (p1["spot"] - p0["spot"])
            bes.append(round(be, 4 if be < 10 else 2))
    return bes


def _build_strategy_obj(
    strat_id: str,
    name: str,
    category: str,
    bias: str,
    summary: str,
    why_use: str,
    legs: list[dict[str, Any]],
    spot: float,
    margin_pct: float,
    sigma: float,
    t_years: float,
    recommended: bool = False,
) -> dict[str, Any]:
    total_qty = abs(legs[0]["qty"]) if legs else 1.0
    net_prem_cash = 0.0
    net_delta = 0.0
    net_gamma = 0.0
    net_theta = 0.0
    net_vega = 0.0
    has_fut = False
    has_short_opt = False

    for leg in legs:
        sign = 1.0 if leg["side"] == "BUY" else -1.0
        q = float(leg["qty"])
        if leg["opt_type"] == "FUT":
            has_fut = True
        else:
            net_prem_cash -= sign * float(leg["premium"]) * q  # positive = net credit
            if sign < 0:
                has_short_opt = True
        net_delta += sign * float(leg["delta"]) * q
        net_gamma += sign * float(leg["gamma"]) * q
        net_theta += sign * float(leg["theta"]) * q
        net_vega += sign * float(leg["vega"]) * q

    net_premium_per_unit = round((-net_prem_cash) / max(1e-9, total_qty), 4 if spot < 10 else 2)

    # 41-point expiry payoff curve from -12% to +12% around Spot
    moves = np.linspace(-0.12, 0.12, 41)
    payoff_curve: list[dict[str, float]] = []
    for mv in moves:
        s_exp = spot * (1.0 + float(mv))
        pnl = sum(_leg_expiry_pnl(leg, s_exp) for leg in legs)
        payoff_curve.append({
            "spot": round(s_exp, 4 if spot < 10 else 2),
            "move_pct": round(float(mv) * 100.0, 2),
            "pnl": round(float(pnl), 2),
        })

    # Detect wide-range extremes for accurate max profit/loss
    pnls = [p["pnl"] for p in payoff_curve]
    max_curve_pnl = max(pnls)
    min_curve_pnl = min(pnls)

    # Check theoretical slope at far wings (+100% / near 0) for unlimited flags
    pnl_high = sum(_leg_expiry_pnl(leg, spot * 3.0) for leg in legs)
    pnl_high2 = sum(_leg_expiry_pnl(leg, spot * 3.5) for leg in legs)
    pnl_zero = sum(_leg_expiry_pnl(leg, max(0.0001, spot * 0.01)) for leg in legs)

    upside_unlimited = (pnl_high2 - pnl_high) > (0.05 * spot * total_qty)
    upside_unlimited_loss = (pnl_high - pnl_high2) > (0.05 * spot * total_qty)

    max_profit: float | str = "UNLIMITED" if upside_unlimited else round(max(max_curve_pnl, pnl_high, pnl_zero), 2)
    max_loss: float | str = "UNLIMITED" if upside_unlimited_loss else round(abs(min(min_curve_pnl, pnl_high, pnl_zero)), 2)

    # Capital / Margin estimate
    notional = spot * total_qty
    if has_fut:
        est_margin = round(notional * margin_pct, 2)
        entry_cost = est_margin
    elif has_short_opt:
        if isinstance(max_loss, float):
            est_margin = round(max(max_loss, notional * 0.04), 2)
        else:
            est_margin = round(notional * margin_pct, 2)
        entry_cost = round(max(0.0, -net_prem_cash), 2) if net_prem_cash < 0 else round(net_prem_cash, 2)
    else:
        entry_cost = round(max(0.0, -net_prem_cash), 2)
        est_margin = entry_cost

    # Approximate POP using lognormal expiry distribution across 200 samples
    std_exp = max(0.01, sigma * math.sqrt(max(1.0 / 365.0, t_years)))
    z_grid = np.linspace(-2.5, 2.5, 81)
    weights = np.exp(-0.5 * z_grid * z_grid)
    weights /= np.sum(weights)
    win_weight = 0.0
    for z, w in zip(z_grid, weights):
        s_t = spot * math.exp(-0.5 * std_exp * std_exp + std_exp * float(z))
        if sum(_leg_expiry_pnl(leg, s_t) for leg in legs) > 0:
            win_weight += float(w)
    pop_pct = round(win_weight * 100.0, 1)

    if isinstance(max_profit, float) and isinstance(max_loss, float) and max_loss > 0:
        rr_label = f"1 : {max_profit / max_loss:.2f}"
    elif max_profit == "UNLIMITED" and isinstance(max_loss, float):
        rr_label = "UNLIMITED UPSIDE"
    else:
        rr_label = "LINEAR 1:1"

    return {
        "id": strat_id,
        "name": name,
        "category": category,
        "bias": bias,
        "summary": summary,
        "why_use": why_use,
        "recommended": recommended,
        "legs": legs,
        "net_premium_per_unit": net_premium_per_unit,
        "is_net_credit": net_prem_cash > 0,
        "entry_cost": round(entry_cost, 2),
        "estimated_margin": round(est_margin, 2),
        "max_profit": max_profit,
        "max_loss": max_loss,
        "breakevens": _compute_breakevens(payoff_curve),
        "pop_pct": pop_pct,
        "risk_reward_label": rr_label,
        "net_greeks": {
            "delta": round(net_delta, 2),
            "gamma": round(net_gamma, 4),
            "theta_daily": round(net_theta, 2),
            "vega": round(net_vega, 2),
        },
        "payoff_curve": payoff_curve,
    }


def build_fno_strategies(
    analysis: dict[str, Any],
    expiry_days: int = 7,
    lots: int = 1,
) -> dict[str, Any]:
    """Generate 6 complete F&O strategies with Greeks, margins, breakevens & expiry payoff curves."""
    ticker = str(analysis["ticker"]).upper()
    market = str(analysis["market"]).upper()
    spot = float(analysis["last_close"])
    factors = analysis.get("factors", {})
    pred = analysis.get("prediction", {})
    tp = analysis.get("trade_plan", {})

    safe_days = max(1, min(90, int(expiry_days)))
    safe_lots = max(1, min(50, int(lots)))
    t_years = safe_days / 365.0

    spec = get_fno_contract_spec(ticker, market, spot)
    lot_size = spec["lot_size"]
    qty = lot_size * safe_lots
    step = spec["strike_step"]
    rate = spec["risk_free_rate"]
    root = spec["root"]
    exp_tag = _expiry_code(safe_days)

    # Implied volatility proxy from annualized realized volatility (floor 12%, cap 160%)
    ann_vol = float(factors.get("ann_volatility_pct", 22.0) or 22.0) / 100.0
    sigma = max(0.12, min(1.60, ann_vol * 1.08))
    atr = max(float(factors.get("atr14", spot * 0.015) or spot * 0.015), spot * 0.004)
    adx = float(factors.get("adx14", 20.0) or 20.0)
    bb_width = float(factors.get("bb_width_pct", 4.0) or 4.0)

    is_up = str(pred.get("direction", "UP")).upper() == "UP"
    decision = str(tp.get("decision", "NO TRADE (WAIT)"))
    is_actionable = not decision.startswith("NO TRADE")

    # Determine auto-recommended strategy from live market regime
    if not is_actionable and adx < 20.0:
        rec_id = "IRON_CONDOR"
    elif bb_width <= 3.2 and adx < 18.0:
        rec_id = "LONG_STRADDLE"
    elif is_actionable and adx >= 24.0:
        rec_id = "VERTICAL_DEBIT_SPREAD"
    elif is_actionable:
        rec_id = "FUTURES_DIRECTIONAL"
    else:
        rec_id = "COVERED_CALL_HEDGE"

    atm = max(step, _round_strike(spot, step))
    # Always compute expected move from annualized volatility & expiry DTE (never intraday candle ATR)
    exp_move = max(step, spot * sigma * math.sqrt(safe_days / 365.0))
    otm_c1 = max(atm + step, _round_strike(atm + exp_move * 0.70, step))
    otm_c2 = max(otm_c1 + step, _round_strike(otm_c1 + exp_move * 0.75, step))
    raw_p1 = _round_strike(atm - exp_move * 0.70, step)
    otm_p1 = min(atm - step, max(step * 0.5, raw_p1))
    if otm_p1 <= 0 or otm_p1 >= atm:
        otm_p1 = max(step * 0.25, round(atm - step, 5))
    raw_p2 = _round_strike(otm_p1 - exp_move * 0.75, step)
    otm_p2 = min(otm_p1 - step * 0.5, max(step * 0.1, raw_p2))
    if otm_p2 <= 0 or otm_p2 >= otm_p1:
        otm_p2 = max(0.0001, round(otm_p1 * 0.8, 5))

    def _opt_leg(side: str, opt_type: str, strike: float) -> dict[str, Any]:
        g = bs_option_greeks(spot, strike, t_years, rate, sigma, opt_type)
        strike_str = f"{int(strike)}" if strike >= 1 and strike == int(strike) else f"{strike:g}"
        return {
            "side": side,
            "opt_type": opt_type,
            "strike": round(strike, 4 if spot < 10 else 2),
            "symbol": f"{root}{exp_tag}{strike_str}{opt_type}",
            "qty": qty,
            "lot_size": lot_size,
            "lots": safe_lots,
            "premium": g["price"],
            "delta": g["delta"],
            "gamma": g["gamma"],
            "theta": g["theta_daily"],
            "vega": g["vega"],
        }

    def _fut_leg(side: str) -> dict[str, Any]:
        return {
            "side": side,
            "opt_type": "FUT",
            "strike": round(spot, 4 if spot < 10 else 2),
            "symbol": f"{root}{exp_tag}FUT",
            "qty": qty,
            "lot_size": lot_size,
            "lots": safe_lots,
            "premium": round(spot, 4 if spot < 10 else 2),
            "delta": 1.0,
            "gamma": 0.0,
            "theta": 0.0,
            "vega": 0.0,
        }

    # 1. Directional Futures
    fut_side = "BUY" if is_up else "SELL"
    s1 = _build_strategy_obj(
        "FUTURES_DIRECTIONAL",
        f"{'Long' if is_up else 'Short'} Futures ({fut_side})",
        "Directional",
        "BULLISH" if is_up else "BEARISH",
        f"{'Buy' if is_up else 'Sell'} {safe_lots} lot(s) of {root} Futures aligned with Quant {pred.get('direction', 'UP')} forecast.",
        "Pure linear delta exposure with zero option theta decay. Pair strictly with ATR Stop Loss.",
        [_fut_leg(fut_side)],
        spot, spec["margin_pct"], sigma, t_years, recommended=(rec_id == "FUTURES_DIRECTIONAL"),
    )

    # 2. Long ATM Option (Call on UP, Put on DOWN)
    opt_dir = "CE" if is_up else "PE"
    s2 = _build_strategy_obj(
        "LONG_OPTION_DIRECTIONAL",
        f"Long ATM {'Call (CE)' if is_up else 'Put (PE)'}",
        "Directional",
        "BULLISH" if is_up else "BEARISH",
        f"Buy {root} {atm:g} {opt_dir} to capture directional breakout with strictly capped risk.",
        "Max loss is strictly limited to option premium paid while upside remains open.",
        [_opt_leg("BUY", opt_dir, atm)],
        spot, spec["margin_pct"], sigma, t_years, recommended=(rec_id == "LONG_OPTION_DIRECTIONAL"),
    )

    # 3. Vertical Debit Spread (Bull Call or Bear Put)
    if is_up:
        sp_name = "Bull Call Spread"
        sp_legs = [_opt_leg("BUY", "CE", atm), _opt_leg("SELL", "CE", otm_c1)]
    else:
        sp_name = "Bear Put Spread"
        sp_legs = [_opt_leg("BUY", "PE", atm), _opt_leg("SELL", "PE", otm_p1)]
    s3 = _build_strategy_obj(
        "VERTICAL_DEBIT_SPREAD",
        sp_name,
        "Spread",
        "BULLISH" if is_up else "BEARISH",
        f"Buy ATM {opt_dir} and sell OTM {opt_dir} to reduce option cost & neutralize time decay.",
        "Defined-risk institutional directional spread with higher probability of profit than naked options.",
        sp_legs,
        spot, spec["margin_pct"], sigma, t_years, recommended=(rec_id == "VERTICAL_DEBIT_SPREAD"),
    )

    # 4. Iron Condor (Neutral / Range Income)
    s4 = _build_strategy_obj(
        "IRON_CONDOR",
        "Iron Condor (Range Income)",
        "Income / Neutral",
        "NEUTRAL",
        f"Sell {otm_p1:g} PE / {otm_c1:g} CE and hedge wings at {otm_p2:g} PE / {otm_c2:g} CE.",
        "Profits from time decay (positive theta) when price stays inside expected ATR range.",
        [
            _opt_leg("SELL", "PE", otm_p1),
            _opt_leg("BUY", "PE", otm_p2),
            _opt_leg("SELL", "CE", otm_c1),
            _opt_leg("BUY", "CE", otm_c2),
        ],
        spot, spec["margin_pct"], sigma, t_years, recommended=(rec_id == "IRON_CONDOR"),
    )

    # 5. Long Straddle (Volatility Breakout)
    s5 = _build_strategy_obj(
        "LONG_STRADDLE",
        "Long Straddle (Volatility)",
        "Volatility",
        "VOLATILE",
        f"Buy both ATM {atm:g} CE and {atm:g} PE to profit from a big move in either direction.",
        "Ideal ahead of macro events, earnings, or Bollinger volatility squeeze expansions.",
        [_opt_leg("BUY", "CE", atm), _opt_leg("BUY", "PE", atm)],
        spot, spec["margin_pct"], sigma, t_years, recommended=(rec_id == "LONG_STRADDLE"),
    )

    # 6. Covered Call (Future + Short OTM Call Yield)
    s6 = _build_strategy_obj(
        "COVERED_CALL_HEDGE",
        "Covered Call (Yield + Hedge)",
        "Hedge",
        "BULLISH",
        f"Long {root} Futures paired with short OTM {otm_c1:g} CE to collect steady premium yield.",
        "Lowers effective breakeven entry cost and cushions mild pullbacks while keeping upside to strike.",
        [_fut_leg("BUY"), _opt_leg("SELL", "CE", otm_c1)],
        spot, spec["margin_pct"], sigma, t_years, recommended=(rec_id == "COVERED_CALL_HEDGE"),
    )

    strategies = [s1, s2, s3, s4, s5, s6]
    # Guarantee exactly one recommended strategy
    if not any(s["recommended"] for s in strategies):
        strategies[0]["recommended"] = True

    # Build 7-strike live Option Chain around ATM
    option_chain: list[dict[str, Any]] = []
    for k_off in range(-3, 4):
        st = round(atm + k_off * step, 4 if spot < 10 else 2)
        if st <= 0:
            continue
        strike_str = f"{int(st)}" if st >= 1 and st == int(st) else f"{st:g}"
        cg = bs_option_greeks(spot, st, t_years, rate, sigma, "CE")
        pg = bs_option_greeks(spot, st, t_years, rate, sigma, "PE")
        option_chain.append({
            "strike": st,
            "is_atm": k_off == 0,
            "call": {
                "symbol": f"{root}{exp_tag}{strike_str}CE",
                "price": cg["price"],
                "delta": cg["delta"],
                "theta": cg["theta_daily"],
                "vega": cg["vega"],
            },
            "put": {
                "symbol": f"{root}{exp_tag}{strike_str}PE",
                "price": pg["price"],
                "delta": pg["delta"],
                "theta": pg["theta_daily"],
                "vega": pg["vega"],
            },
        })

    return {
        "ticker": ticker,
        "name": analysis.get("name", ticker),
        "market": market,
        "spot": round(spot, 4 if spot < 10 else 2),
        "spec": spec,
        "expiry_days": safe_days,
        "expiry_code": exp_tag,
        "lots": safe_lots,
        "qty": qty,
        "iv_pct": round(sigma * 100.0, 1),
        "adx14": round(adx, 1),
        "quant_direction": pred.get("direction", "UP"),
        "quant_decision": decision,
        "recommended_strategy_id": rec_id,
        "option_chain": option_chain,
        "strategies": strategies,
    }


def reprice_fno_position_pnl(position: dict[str, Any], live_spot: float) -> tuple[float, float]:
    """Mark-to-market an open Paper F&O position using live underlying Spot & Black-Scholes."""
    s = max(1e-6, float(live_spot))
    legs = position.get("legs") or []
    iv = max(0.10, float(position.get("iv_pct", 22.0)) / 100.0)
    rate = float(position.get("risk_free_rate", 0.06))
    expiry_days = max(1, int(position.get("expiry_days", 7)))
    t_years = expiry_days / 365.0

    # Estimate remaining days gently from open timestamp
    try:
        opened = datetime.strptime(str(position.get("timestamp", "")), "%Y-%m-%d %H:%M:%S UTC").replace(tzinfo=timezone.utc)
        elapsed_days = max(0.0, (datetime.now(timezone.utc) - opened).total_seconds() / 86400.0)
        rem_days = max(0.25, expiry_days - elapsed_days)
        t_years = rem_days / 365.0
    except Exception:
        pass

    total_pnl = 0.0
    for leg in legs:
        sign = 1.0 if leg["side"] == "BUY" else -1.0
        qty = float(leg["qty"])
        entry = float(leg["premium"])
        otype = leg["opt_type"]
        if otype == "FUT":
            curr_val = s
        else:
            curr_val = bs_option_greeks(s, float(leg["strike"]), t_years, rate, iv, otype)["price"]
        total_pnl += sign * (curr_val - entry) * qty

    base_cap = max(1.0, float(position.get("estimated_margin") or position.get("entry_cost") or 1.0))
    pnl_pct = (total_pnl / base_cap) * 100.0
    return round(total_pnl, 2), round(pnl_pct, 2)
