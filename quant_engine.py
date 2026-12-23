"""Quantitative multi-factor prediction, anti-overfit backtest, trade decision & risk engine."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
import math
import re
import threading
import time
from typing import Any

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.metrics import accuracy_score
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
import yfinance as yf

from predictor import (
    _compute_adx,
    build_ensemble,
    build_fast_ensemble,
    build_features,
    default_period_for_interval,
    fetch_ohlcv,
    fetch_recent_quote,
    generate_synthetic_ohlcv,
    normalize_interval,
)


TERMINAL_MARKETS: dict[str, list[dict[str, str]]] = {
    "INDIA": [
        {"ticker": "^NSEI", "name": "NIFTY 50 Index", "sector": "Benchmark"},
        {"ticker": "^BSESN", "name": "BSE SENSEX", "sector": "Benchmark"},
        {"ticker": "^NSEBANK", "name": "NIFTY Bank Index", "sector": "Banking Benchmark"},
        {"ticker": "RELIANCE.NS", "name": "Reliance Industries", "sector": "Energy & Telecom"},
        {"ticker": "TCS.NS", "name": "Tata Consultancy Services", "sector": "IT Services"},
        {"ticker": "HDFCBANK.NS", "name": "HDFC Bank", "sector": "Banking"},
        {"ticker": "INFY.NS", "name": "Infosys", "sector": "IT Services"},
        {"ticker": "ICICIBANK.NS", "name": "ICICI Bank", "sector": "Banking"},
        {"ticker": "BHARTIARTL.NS", "name": "Bharti Airtel", "sector": "Telecom"},
        {"ticker": "SBIN.NS", "name": "State Bank of India", "sector": "Banking"},
        {"ticker": "ITC.NS", "name": "ITC Limited", "sector": "FMCG"},
        {"ticker": "LT.NS", "name": "Larsen & Toubro", "sector": "Infrastructure"},
        {"ticker": "HINDUNILVR.NS", "name": "Hindustan Unilever", "sector": "FMCG"},
        {"ticker": "HAL.NS", "name": "Hindustan Aeronautics", "sector": "Defence"},
        {"ticker": "SIEMENS.NS", "name": "Siemens India", "sector": "Industrials"},
        {"ticker": "DLF.NS", "name": "DLF Limited", "sector": "Real Estate"},
        {"ticker": "PIDILITIND.NS", "name": "Pidilite Industries", "sector": "Chemicals"},
        {"ticker": "VBL.NS", "name": "Varun Beverages", "sector": "Beverages"},
        {"ticker": "CHOLAFIN.NS", "name": "Cholamandalam Inv", "sector": "NBFC"},
        {"ticker": "RECLTD.NS", "name": "REC Limited", "sector": "Power Finance"},
        {"ticker": "PFC.NS", "name": "Power Finance Corp", "sector": "Power Finance"},
        {"ticker": "IOC.NS", "name": "Indian Oil Corp", "sector": "Energy"},
        {"ticker": "GAIL.NS", "name": "GAIL India", "sector": "Gas Utility"},
        {"ticker": "VEDL.NS", "name": "Vedanta Limited", "sector": "Metals & Mining"},
        {"ticker": "TATAPOWER.NS", "name": "Tata Power", "sector": "Power"},
        {"ticker": "INDIGO.NS", "name": "InterGlobe Aviation", "sector": "Aviation"},
        {"ticker": "GODREJCP.NS", "name": "Godrej Consumer", "sector": "FMCG"},
        {"ticker": "DABUR.NS", "name": "Dabur India", "sector": "FMCG"},
        {"ticker": "HAVELLS.NS", "name": "Havells India", "sector": "Electricals"},
        {"ticker": "ABB.NS", "name": "ABB India", "sector": "Automation"},
        {"ticker": "BANKBARODA.NS", "name": "Bank of Baroda", "sector": "PSU Bank"},
        {"ticker": "PNB.NS", "name": "Punjab National Bank", "sector": "PSU Bank"},
        {"ticker": "DMART.NS", "name": "Avenue Supermarts (DMart)", "sector": "Retail"},
        {"ticker": "SUZLON.NS", "name": "Suzlon Energy", "sector": "Renewable Energy"},
    ],
    "GLOBAL": [
        {"ticker": "^GSPC", "name": "S&P 500 Index", "sector": "US Benchmark"},
        {"ticker": "^IXIC", "name": "NASDAQ Composite", "sector": "US Tech"},
        {"ticker": "^DJI", "name": "Dow Jones Industrial", "sector": "US Blue Chip"},
        {"ticker": "^FTSE", "name": "FTSE 100 (UK)", "sector": "Europe Benchmark"},
        {"ticker": "^GDAXI", "name": "DAX 40 (Germany)", "sector": "Europe Benchmark"},
        {"ticker": "^N225", "name": "Nikkei 225 (Japan)", "sector": "Asia Benchmark"},
        {"ticker": "^HSI", "name": "Hang Seng (Hong Kong)", "sector": "Asia Benchmark"},
        {"ticker": "^AXJO", "name": "ASX 200 (Australia)", "sector": "APAC Benchmark"},
        {"ticker": "^KS11", "name": "KOSPI (South Korea)", "sector": "APAC Benchmark"},
        {"ticker": "AAPL", "name": "Apple Inc.", "sector": "Mega-Cap Tech"},
        {"ticker": "MSFT", "name": "Microsoft Corp.", "sector": "Mega-Cap Tech"},
        {"ticker": "NVDA", "name": "NVIDIA Corp.", "sector": "Semiconductors"},
        {"ticker": "GOOGL", "name": "Alphabet Inc.", "sector": "Tech & AI"},
        {"ticker": "AMZN", "name": "Amazon.com Inc.", "sector": "Cloud & Retail"},
        {"ticker": "META", "name": "Meta Platforms", "sector": "Social & AI"},
        {"ticker": "TSLA", "name": "Tesla Inc.", "sector": "EV & Robotics"},
        {"ticker": "BRK-B", "name": "Berkshire Hathaway", "sector": "Diversified"},
        {"ticker": "TSM", "name": "TSMC (Taiwan Semi)", "sector": "Semiconductors"},
        {"ticker": "AVGO", "name": "Broadcom Inc.", "sector": "Semiconductors"},
        {"ticker": "LLY", "name": "Eli Lilly & Co.", "sector": "Pharma"},
        {"ticker": "JPM", "name": "JPMorgan Chase", "sector": "Banking"},
        {"ticker": "WMT", "name": "Walmart Inc.", "sector": "Retail"},
        {"ticker": "V", "name": "Visa Inc.", "sector": "Payments"},
        {"ticker": "MA", "name": "Mastercard Inc.", "sector": "Payments"},
        {"ticker": "XOM", "name": "Exxon Mobil", "sector": "Energy"},
        {"ticker": "UNH", "name": "UnitedHealth Group", "sector": "Healthcare"},
        {"ticker": "ORCL", "name": "Oracle Corp.", "sector": "Enterprise Cloud"},
        {"ticker": "COST", "name": "Costco Wholesale", "sector": "Retail"},
        {"ticker": "JNJ", "name": "Johnson & Johnson", "sector": "Healthcare"},
        {"ticker": "PG", "name": "Procter & Gamble", "sector": "Consumer"},
        {"ticker": "HD", "name": "Home Depot", "sector": "Retail"},
        {"ticker": "NFLX", "name": "Netflix Inc.", "sector": "Media"},
        {"ticker": "AMD", "name": "Advanced Micro Devices", "sector": "Semiconductors"},
        {"ticker": "ADBE", "name": "Adobe Inc.", "sector": "Software"},
        {"ticker": "CRM", "name": "Salesforce Inc.", "sector": "Cloud SaaS"},
        {"ticker": "ASML", "name": "ASML Holding", "sector": "Lithography"},
        {"ticker": "NVO", "name": "Novo Nordisk", "sector": "Pharma"},
        {"ticker": "KO", "name": "Coca-Cola Co.", "sector": "Consumer"},
        {"ticker": "PEP", "name": "PepsiCo Inc.", "sector": "Consumer"},
        {"ticker": "PLTR", "name": "Palantir Technologies", "sector": "AI & Defence"},
        {"ticker": "COIN", "name": "Coinbase Global", "sector": "Crypto Exchange"},
        {"ticker": "ARM", "name": "Arm Holdings", "sector": "Chip Design"},
        {"ticker": "UBER", "name": "Uber Technologies", "sector": "Mobility"},
        {"ticker": "SHOP", "name": "Shopify Inc.", "sector": "E-Commerce"},
        {"ticker": "PANW", "name": "Palo Alto Networks", "sector": "Cybersecurity"},
        {"ticker": "CRWD", "name": "CrowdStrike", "sector": "Cybersecurity"},
        {"ticker": "MU", "name": "Micron Technology", "sector": "Memory Chips"},
        {"ticker": "QCOM", "name": "Qualcomm Inc.", "sector": "Mobile Chips"},
        {"ticker": "INTC", "name": "Intel Corp.", "sector": "Semiconductors"},
        {"ticker": "GS", "name": "Goldman Sachs", "sector": "Investment Bank"},
        {"ticker": "BLK", "name": "BlackRock Inc.", "sector": "Asset Mgmt"},
        {"ticker": "BABA", "name": "Alibaba Group", "sector": "China Tech"},
        {"ticker": "SONY", "name": "Sony Group", "sector": "Japan Tech"},
        {"ticker": "SAP", "name": "SAP SE", "sector": "Enterprise Software"},
    ],
    "CRYPTO": [
        {"ticker": "BTC-USD", "name": "Bitcoin", "sector": "Layer 1"},
        {"ticker": "ETH-USD", "name": "Ethereum", "sector": "Smart Contracts"},
        {"ticker": "SOL-USD", "name": "Solana", "sector": "Layer 1"},
        {"ticker": "BNB-USD", "name": "BNB", "sector": "Exchange / L1"},
        {"ticker": "XRP-USD", "name": "XRP", "sector": "Payments"},
        {"ticker": "DOGE-USD", "name": "Dogecoin", "sector": "PoW"},
        {"ticker": "ADA-USD", "name": "Cardano", "sector": "Layer 1"},
        {"ticker": "AVAX-USD", "name": "Avalanche", "sector": "Layer 1"},
        {"ticker": "LINK-USD", "name": "Chainlink", "sector": "Oracle"},
        {"ticker": "DOT-USD", "name": "Polkadot", "sector": "Interoperability"},
        {"ticker": "TON-USD", "name": "Toncoin", "sector": "Layer 1"},
        {"ticker": "SUI-USD", "name": "Sui", "sector": "Layer 1"},
        {"ticker": "SHIB-USD", "name": "Shiba Inu", "sector": "Meme"},
        {"ticker": "LTC-USD", "name": "Litecoin", "sector": "Payments"},
        {"ticker": "UNI-USD", "name": "Uniswap", "sector": "DeFi DEX"},
        {"ticker": "NEAR-USD", "name": "NEAR Protocol", "sector": "AI / L1"},
        {"ticker": "APT-USD", "name": "Aptos", "sector": "Layer 1"},
        {"ticker": "TRX-USD", "name": "TRON", "sector": "Layer 1"},
        {"ticker": "BCH-USD", "name": "Bitcoin Cash", "sector": "Payments"},
        {"ticker": "ATOM-USD", "name": "Cosmos", "sector": "Interchain"},
        {"ticker": "ICP-USD", "name": "Internet Computer", "sector": "Cloud L1"},
        {"ticker": "ARB-USD", "name": "Arbitrum", "sector": "Layer 2"},
        {"ticker": "OP-USD", "name": "Optimism", "sector": "Layer 2"},
        {"ticker": "INJ-USD", "name": "Injective", "sector": "DeFi L1"},
        {"ticker": "WLD-USD", "name": "Worldcoin", "sector": "AI / Identity"},
    ],
    "FOREX": [
        {"ticker": "USDINR=X", "name": "USD / INR", "sector": "Indian Rupee"},
        {"ticker": "EURUSD=X", "name": "EUR / USD", "sector": "Major FX"},
        {"ticker": "GBPUSD=X", "name": "GBP / USD", "sector": "Major FX"},
        {"ticker": "USDJPY=X", "name": "USD / JPY", "sector": "Major FX"},
        {"ticker": "AUDUSD=X", "name": "AUD / USD", "sector": "Commodity FX"},
        {"ticker": "EURINR=X", "name": "EUR / INR", "sector": "Cross INR"},
        {"ticker": "DX-Y.NYB", "name": "US Dollar Index (DXY)", "sector": "Dollar Benchmark"},
    ],
    "METALS": [
        {"ticker": "GC=F", "name": "Gold Futures (COMEX)", "sector": "Precious Metal"},
        {"ticker": "SI=F", "name": "Silver Futures (COMEX)", "sector": "Precious Metal"},
        {"ticker": "CL=F", "name": "WTI Crude Oil Futures", "sector": "Energy Commodity"},
        {"ticker": "GLD", "name": "SPDR Gold Trust ETF", "sector": "Gold ETF"},
        {"ticker": "SLV", "name": "iShares Silver Trust ETF", "sector": "Silver ETF"},
        {"ticker": "GOLDBEES.NS", "name": "Nippon Gold BeES (India)", "sector": "India Gold ETF"},
        {"ticker": "SILVERBEES.NS", "name": "Nippon Silver BeES (India)", "sector": "India Silver ETF"},
        {"ticker": "BZ=F", "name": "Brent Crude Oil Futures", "sector": "Energy Commodity"},
        {"ticker": "NG=F", "name": "Natural Gas Futures", "sector": "Energy Commodity"},
        {"ticker": "HG=F", "name": "Copper Futures (COMEX)", "sector": "Industrial Metal"},
    ],
    "NIFTY50": [
        {"ticker": "RELIANCE.NS", "name": "Reliance Industries", "sector": "Energy & Telecom"},
        {"ticker": "TCS.NS", "name": "Tata Consultancy Services", "sector": "IT Services"},
        {"ticker": "HDFCBANK.NS", "name": "HDFC Bank", "sector": "Banking"},
        {"ticker": "BHARTIARTL.NS", "name": "Bharti Airtel", "sector": "Telecom"},
        {"ticker": "ICICIBANK.NS", "name": "ICICI Bank", "sector": "Banking"},
        {"ticker": "INFY.NS", "name": "Infosys", "sector": "IT Services"},
        {"ticker": "SBIN.NS", "name": "State Bank of India", "sector": "Banking"},
        {"ticker": "HINDUNILVR.NS", "name": "Hindustan Unilever", "sector": "FMCG"},
        {"ticker": "ITC.NS", "name": "ITC Limited", "sector": "FMCG"},
        {"ticker": "LT.NS", "name": "Larsen & Toubro", "sector": "Infrastructure"},
        {"ticker": "HCLTECH.NS", "name": "HCL Technologies", "sector": "IT Services"},
        {"ticker": "BAJFINANCE.NS", "name": "Bajaj Finance", "sector": "Financials"},
        {"ticker": "SUNPHARMA.NS", "name": "Sun Pharma", "sector": "Pharma"},
        {"ticker": "MARUTI.NS", "name": "Maruti Suzuki", "sector": "Auto"},
        {"ticker": "KOTAKBANK.NS", "name": "Kotak Mahindra Bank", "sector": "Banking"},
        {"ticker": "M&M.NS", "name": "Mahindra & Mahindra", "sector": "Auto"},
        {"ticker": "AXISBANK.NS", "name": "Axis Bank", "sector": "Banking"},
        {"ticker": "ULTRACEMCO.NS", "name": "UltraTech Cement", "sector": "Materials"},
        {"ticker": "TITAN.NS", "name": "Titan Company", "sector": "Consumer"},
        {"ticker": "NTPC.NS", "name": "NTPC Limited", "sector": "Utilities"},
        {"ticker": "ONGC.NS", "name": "ONGC", "sector": "Energy"},
        {"ticker": "BEL.NS", "name": "Bharat Electronics", "sector": "Defence"},
        {"ticker": "ADANIPORTS.NS", "name": "Adani Ports", "sector": "Infrastructure"},
        {"ticker": "ADANIENT.NS", "name": "Adani Enterprises", "sector": "Conglomerate"},
        {"ticker": "POWERGRID.NS", "name": "Power Grid Corp", "sector": "Utilities"},
        {"ticker": "JSWSTEEL.NS", "name": "JSW Steel", "sector": "Metals"},
        {"ticker": "TATASTEEL.NS", "name": "Tata Steel", "sector": "Metals"},
        {"ticker": "COALINDIA.NS", "name": "Coal India", "sector": "Mining"},
        {"ticker": "BAJAJ-AUTO.NS", "name": "Bajaj Auto", "sector": "Auto"},
        {"ticker": "BAJAJFINSV.NS", "name": "Bajaj Finserv", "sector": "Financials"},
        {"ticker": "ASIANPAINT.NS", "name": "Asian Paints", "sector": "Consumer"},
        {"ticker": "NESTLEIND.NS", "name": "Nestle India", "sector": "FMCG"},
        {"ticker": "TRENT.NS", "name": "Trent Limited", "sector": "Retail"},
        {"ticker": "GRASIM.NS", "name": "Grasim Industries", "sector": "Materials"},
        {"ticker": "TECHM.NS", "name": "Tech Mahindra", "sector": "IT Services"},
        {"ticker": "HINDALCO.NS", "name": "Hindalco Industries", "sector": "Metals"},
        {"ticker": "EICHERMOT.NS", "name": "Eicher Motors", "sector": "Auto"},
        {"ticker": "WIPRO.NS", "name": "Wipro Limited", "sector": "IT Services"},
        {"ticker": "SHRIRAMFIN.NS", "name": "Shriram Finance", "sector": "Financials"},
        {"ticker": "CIPLA.NS", "name": "Cipla Limited", "sector": "Pharma"},
        {"ticker": "DRREDDY.NS", "name": "Dr. Reddy's Labs", "sector": "Pharma"},
        {"ticker": "APOLLOHOSP.NS", "name": "Apollo Hospitals", "sector": "Healthcare"},
        {"ticker": "TATACONSUM.NS", "name": "Tata Consumer Products", "sector": "FMCG"},
        {"ticker": "TATAMOTORS.NS", "name": "Tata Motors", "sector": "Auto"},
        {"ticker": "SBILIFE.NS", "name": "SBI Life Insurance", "sector": "Insurance"},
        {"ticker": "HDFCLIFE.NS", "name": "HDFC Life Insurance", "sector": "Insurance"},
        {"ticker": "HEROMOTOCO.NS", "name": "Hero MotoCorp", "sector": "Auto"},
        {"ticker": "INDUSINDBK.NS", "name": "IndusInd Bank", "sector": "Banking"},
        {"ticker": "BPCL.NS", "name": "Bharat Petroleum", "sector": "Energy"},
        {"ticker": "JIOFIN.NS", "name": "Jio Financial Services", "sector": "Financials"},
        {"ticker": "SUZLON.NS", "name": "Suzlon Energy", "sector": "Renewable Energy"},
    ],
}

BULLISH_LEXICON: dict[str, float] = {
    "surge": 2.0, "surges": 2.0, "surging": 2.0, "soar": 2.0, "soars": 2.0,
    "rally": 1.8, "rallies": 1.8, "rallying": 1.8, "breakout": 1.8, "skyrocket": 2.0,
    "bullish": 2.0, "outperform": 1.7, "upgrade": 1.7, "upgraded": 1.7, "upgrades": 1.7,
    "beat": 1.5, "beats": 1.5, "record": 1.3, "highs": 1.4, "all-time high": 2.0,
    "growth": 1.2, "strong": 1.2, "gain": 1.2, "gains": 1.2, "rise": 1.2, "rises": 1.2,
    "rising": 1.2, "jump": 1.5, "jumps": 1.5, "boost": 1.4, "boosts": 1.4,
    "buy": 1.3, "accumulate": 1.4, "inflow": 1.5, "inflows": 1.5, "adoption": 1.4,
    "approval": 1.6, "approved": 1.6, "partnership": 1.3, "expansion": 1.3,
    "profit": 1.2, "profits": 1.2, "buyback": 1.5, "dividend": 1.1, "rebound": 1.4,
    "recovery": 1.3, "optimism": 1.3, "optimistic": 1.3, "momentum": 1.1,
    "cut rates": 1.4, "rate cut": 1.4, "tailwind": 1.3, "positive": 1.1,
}

BEARISH_LEXICON: dict[str, float] = {
    "crash": 2.0, "crashes": 2.0, "plunge": 2.0, "plunges": 2.0, "plunging": 2.0,
    "slump": 1.8, "slumps": 1.8, "selloff": 1.9, "sell-off": 1.9, "tumble": 1.8,
    "tumbles": 1.8, "bearish": 2.0, "downgrade": 1.8, "downgraded": 1.8,
    "miss": 1.6, "misses": 1.6, "missed": 1.6, "decline": 1.4, "declines": 1.4,
    "drop": 1.4, "drops": 1.4, "fall": 1.3, "falls": 1.3, "falling": 1.3,
    "loss": 1.4, "losses": 1.4, "weak": 1.3, "weakness": 1.3, "warning": 1.5,
    "warn": 1.4, "warns": 1.4, "cut": 1.1, "cuts": 1.1, "layoff": 1.5, "layoffs": 1.5,
    "lawsuit": 1.7, "sued": 1.7, "probe": 1.5, "investigation": 1.5, "sec": 0.9,
    "hack": 2.0, "hacked": 2.0, "exploit": 1.9, "bankruptcy": 2.2, "default": 2.0,
    "outflow": 1.5, "outflows": 1.5, "recession": 1.8, "inflation": 1.1,
    "tariff": 1.3, "tariffs": 1.3, "bubble": 1.3, "overvalued": 1.4, "risk": 1.0,
    "volatility": 0.9, "fear": 1.3, "uncertain": 1.1, "uncertainty": 1.1, "halt": 1.5,
    "ban": 1.7, "fine": 1.4, "penalty": 1.5, "liquidation": 1.7, "liquidations": 1.7,
}

NEGATIONS = {"not", "no", "never", "without", "despite", "neither", "hardly", "barely"}

NEWS_FALLBACK_TICKER: dict[str, str] = {
    "GC=F": "GLD",
    "SI=F": "SLV",
    "GOLDBEES.NS": "GLD",
    "SILVERBEES.NS": "SLV",
    "USDINR=X": "^NSEI",
    "EURINR=X": "^NSEI",
    "EURUSD=X": "^GSPC",
    "GBPUSD=X": "^GSPC",
    "USDJPY=X": "^GSPC",
    "AUDUSD=X": "^GSPC",
    "DX-Y.NYB": "^GSPC",
}

BARS_PER_YEAR_EQUITY: dict[str, float] = {
    "1m": 252.0 * 390.0,
    "3m": 252.0 * 130.0,
    "5m": 252.0 * 78.0,
    "15m": 252.0 * 26.0,
    "1h": 252.0 * 6.5,
    "1d": 252.0,
    "1wk": 52.0,
}

BARS_PER_YEAR_24X7: dict[str, float] = {
    "1m": 365.0 * 1440.0,
    "3m": 365.0 * 480.0,
    "5m": 365.0 * 288.0,
    "15m": 365.0 * 96.0,
    "1h": 365.0 * 24.0,
    "1d": 365.0,
    "1wk": 52.0,
}


@dataclass
class NewsArticle:
    title: str
    summary: str
    publisher: str
    published_at: str
    url: str
    sentiment_label: str
    sentiment_score: float
    image_url: str = ""


def _infer_market_and_name(ticker: str, market_hint: str | None = None) -> tuple[str, str]:
    upper = ticker.strip().upper()
    for mkt, items in TERMINAL_MARKETS.items():
        for entry in items:
            if entry["ticker"].upper() == upper:
                resolved = "INDIA" if mkt == "NIFTY50" else mkt
                return resolved, entry["name"]
    if market_hint:
        hint = market_hint.upper()
        if hint == "COMMODITIES":
            hint = "METALS"
        if hint in TERMINAL_MARKETS:
            return ("INDIA" if hint == "NIFTY50" else hint), upper
    if upper in {"GC=F", "SI=F", "GLD", "SLV", "GOLDBEES.NS", "SILVERBEES.NS", "CL=F", "BZ=F", "NG=F", "HG=F"}:
        return "METALS", upper
    if upper.endswith("=X") or upper == "DX-Y.NYB":
        return "FOREX", upper
    if upper.endswith((".NS", ".BO")) or upper in {"^NSEI", "^BSESN", "^NSEBANK"}:
        return "INDIA", upper
    if upper.endswith("-USD") or upper.endswith("-USDT"):
        return "CRYPTO", upper
    return "GLOBAL", upper


def _default_slippage_bps(market: str) -> float:
    if market == "CRYPTO":
        return 10.0
    if market == "FOREX":
        return 2.0
    return 4.0


def _format_bar_ts(ts: Any, interval: str) -> str:
    if not hasattr(ts, "strftime"):
        return str(ts)
    if interval in {"1m", "3m", "5m", "15m", "1h"}:
        return ts.strftime("%Y-%m-%d %H:%M")
    return ts.strftime("%Y-%m-%d")


def score_text_sentiment(text: str) -> tuple[str, float]:
    """Score headline/summary text into (BULLISH|BEARISH|NEUTRAL, score in [-1, 1])."""
    cleaned = re.sub(r"[^a-z0-9%+\-\s]", " ", (text or "").lower())
    tokens = cleaned.split()
    if not tokens:
        return "NEUTRAL", 0.0

    raw_score = 0.0
    for phrase, weight in BULLISH_LEXICON.items():
        if " " in phrase and phrase in cleaned:
            raw_score += weight
    for phrase, weight in BEARISH_LEXICON.items():
        if " " in phrase and phrase in cleaned:
            raw_score -= weight

    for i, tok in enumerate(tokens):
        negated = any(tokens[j] in NEGATIONS for j in range(max(0, i - 2), i))
        sign = -0.6 if negated else 1.0
        if tok in BULLISH_LEXICON and " " not in tok:
            raw_score += sign * BULLISH_LEXICON[tok]
        elif tok in BEARISH_LEXICON and " " not in tok:
            raw_score -= sign * BEARISH_LEXICON[tok]

    norm = float(math.tanh(raw_score / 2.8))
    if norm >= 0.15:
        return "BULLISH", round(norm, 3)
    if norm <= -0.15:
        return "BEARISH", round(norm, 3)
    return "NEUTRAL", round(norm, 3)


def _extract_news_item(raw_item: dict[str, Any]) -> NewsArticle | None:
    content = raw_item.get("content") if isinstance(raw_item.get("content"), dict) else raw_item
    if not isinstance(content, dict):
        return None

    title = str(content.get("title") or "").strip()
    if not title:
        return None

    summary = str(content.get("summary") or content.get("description") or "").strip()
    if len(summary) > 260:
        summary = summary[:257].rstrip() + "..."

    provider = content.get("provider")
    if isinstance(provider, dict):
        publisher = str(provider.get("displayName") or provider.get("name") or "Yahoo Finance")
    else:
        publisher = str(content.get("publisher") or provider or "Yahoo Finance")

    pub_date = content.get("pubDate") or content.get("displayTime") or ""
    if not pub_date and content.get("providerPublishTime"):
        ts = pd.to_datetime(content["providerPublishTime"], unit="s", utc=True)
        pub_date = ts.strftime("%Y-%m-%d %H:%M UTC")
    elif pub_date:
        pub_date = str(pub_date).replace("T", " ").replace("Z", " UTC")[:19]

    canonical = content.get("canonicalUrl")
    click_through = content.get("clickThroughUrl")
    url = ""
    if isinstance(canonical, dict) and canonical.get("url"):
        url = str(canonical["url"])
    elif isinstance(click_through, dict) and click_through.get("url"):
        url = str(click_through["url"])
    elif content.get("link"):
        url = str(content["link"])

    image_url = ""
    thumb = content.get("thumbnail")
    if isinstance(thumb, dict):
        if thumb.get("originalUrl"):
            image_url = str(thumb["originalUrl"])
        elif isinstance(thumb.get("resolutions"), list) and thumb["resolutions"]:
            first_res = thumb["resolutions"][0]
            if isinstance(first_res, dict) and first_res.get("url"):
                image_url = str(first_res["url"])

    label, score = score_text_sentiment(f"{title}. {summary}")
    return NewsArticle(
        title=title,
        summary=summary,
        publisher=publisher,
        published_at=pub_date or "Recent",
        url=url,
        sentiment_label=label,
        sentiment_score=score,
        image_url=image_url,
    )


_TICKER_NEWS_CACHE: dict[tuple[str, bool], tuple[float, dict[str, Any]]] = {}
_TICKER_NEWS_LOCK = threading.Lock()
_TICKER_NEWS_TTL_SEC = 300.0


def fetch_and_score_news(
    ticker: str,
    count: int = 12,
    demo: bool = False,
    cache_only: bool = False,
) -> dict[str, Any]:
    """Fetch latest ticker news (with macro proxy fallback for FX/metals) and score sentiment."""
    clean_sym = ticker.strip().upper()
    cache_key = (clean_sym, demo)
    now = time.time()
    with _TICKER_NEWS_LOCK:
        cached = _TICKER_NEWS_CACHE.get(cache_key)
        if cached is not None and (now - cached[0]) < _TICKER_NEWS_TTL_SEC:
            return cached[1]

    if cache_only and not demo:
        return {
            "condition": "NEUTRAL",
            "score_pct": 0.0,
            "article_count": 0,
            "bullish_count": 0,
            "bearish_count": 0,
            "neutral_count": 0,
            "reason": "Fast-scan mode (open full chart for live ticker headlines).",
            "articles": [],
        }

    proxy_used: str | None = None
    if demo:
        sample = [
            {
                "title": f"{clean_sym} posts strong momentum as institutional inflows rise",
                "summary": "Analysts highlight resilient volume and positive multi-week breakout structure.",
                "publisher": "Terminal Demo Wire",
                "pubDate": "2026-11-30 14:30 UTC",
                "link": "",
            },
            {
                "title": f"Traders watch macro volatility ahead of key rate decision affecting {clean_sym}",
                "summary": "Options pricing reflects balanced positioning near short-term moving averages.",
                "publisher": "Global Markets Desk",
                "pubDate": "2026-11-30 11:15 UTC",
                "link": "",
            },
        ]
        articles = [a for a in (_extract_news_item(x) for x in sample) if a is not None]
    else:
        articles = []
        candidates = [clean_sym]
        if clean_sym in NEWS_FALLBACK_TICKER:
            candidates.append(NEWS_FALLBACK_TICKER[clean_sym])
        for idx, cand in enumerate(candidates):
            try:
                tk = yf.Ticker(cand)
                raw_news = tk.get_news(count=count, tab="news") or []
                for item in raw_news:
                    parsed = _extract_news_item(item)
                    if parsed is not None:
                        articles.append(parsed)
                if articles:
                    if idx > 0:
                        proxy_used = cand
                    break
            except Exception:
                continue

    bullish_count = sum(1 for a in articles if a.sentiment_label == "BULLISH")
    bearish_count = sum(1 for a in articles if a.sentiment_label == "BEARISH")
    neutral_count = sum(1 for a in articles if a.sentiment_label == "NEUTRAL")

    if articles:
        weights = np.array([math.exp(-0.12 * i) for i in range(len(articles))], dtype=float)
        scores = np.array([a.sentiment_score for a in articles], dtype=float)
        weighted_score = float(np.sum(weights * scores) / np.sum(weights))
    else:
        weighted_score = 0.0

    score_pct = round(weighted_score * 100.0, 1)
    proxy_note = f" (via {proxy_used} macro feed)" if proxy_used else ""
    if weighted_score >= 0.10:
        condition = "BULLISH"
        reason = (
            f"Headline flow tilts positive{proxy_note} ({bullish_count} bullish vs {bearish_count} bearish "
            f"across {len(articles)} articles)."
        )
    elif weighted_score <= -0.10:
        condition = "BEARISH"
        reason = (
            f"Headline flow tilts cautious/negative{proxy_note} ({bearish_count} bearish vs {bullish_count} bullish "
            f"across {len(articles)} articles)."
        )
    elif articles:
        condition = "NEUTRAL"
        reason = (
            f"Mixed/balanced news tone{proxy_note} ({bullish_count} bullish, {bearish_count} bearish, "
            f"{neutral_count} neutral across {len(articles)} articles)."
        )
    else:
        condition = "NEUTRAL"
        reason = "No recent ticker-specific news headlines returned by Yahoo Finance."

    payload = {
        "condition": condition,
        "score_pct": score_pct,
        "article_count": len(articles),
        "bullish_count": bullish_count,
        "bearish_count": bearish_count,
        "neutral_count": neutral_count,
        "reason": reason,
        "articles": [asdict(a) for a in articles],
    }
    with _TICKER_NEWS_LOCK:
        _TICKER_NEWS_CACHE[cache_key] = (time.time(), payload)
    return payload


SECTOR_NEWS_SOURCES: dict[str, list[str]] = {
    "GEOPOLITICS": ["GC=F", "CL=F", "DX-Y.NYB"],
    "BUSINESS": ["AAPL", "MSFT", "JPM"],
    "ECONOMIC": ["^GSPC", "TLT", "^TNX"],
    "GLOBAL": ["^GSPC", "^IXIC", "NVDA"],
    "INDIAN": ["^NSEI", "RELIANCE.NS", "HDFCBANK.NS"],
    "CRYPTO": ["BTC-USD", "ETH-USD", "SOL-USD"],
}

SECTOR_KEYWORDS: dict[str, set[str]] = {
    "GEOPOLITICS": {
        "war", "tariff", "tariffs", "sanction", "sanctions", "china", "russia", "ukraine",
        "middle east", "opec", "geopolit", "nato", "defense", "iran", "oil", "trade war",
        "election", "border", "export ban",
    },
    "ECONOMIC": {
        "fed", "rbi", "inflation", "cpi", "gdp", "jobs", "payroll", "rate", "rates",
        "treasury", "yield", "recession", "central bank", "monetary", "pmi", "unemployment",
        "fiscal", "deficit", "interest",
    },
    "CRYPTO": {
        "bitcoin", "btc", "ethereum", "eth", "crypto", "blockchain", "solana", "sol",
        "token", "defi", "stablecoin", "binance", "coinbase", "sec", "etf", "halving",
    },
    "INDIAN": {
        "india", "nifty", "sensex", "nse", "bse", "rbi", "rupee", "inr", "mumbai",
        "reliance", "tcs", "hdfc", "infosys", "icici", "adani", "sbi",
    },
    "BUSINESS": {
        "earnings", "revenue", "profit", "merger", "acquisition", "ceo", "quarter",
        "guidance", "deal", "dividend", "buyback", "layoff", "cloud", "ai", "chip",
    },
}


def _classify_article_sector(title: str, summary: str, default_sector: str) -> str:
    text = f"{title} {summary}".lower()
    for sec in ("GEOPOLITICS", "CRYPTO", "INDIAN", "ECONOMIC", "BUSINESS"):
        if any(kw in text for kw in SECTOR_KEYWORDS[sec]):
            return sec
    return default_sector


def fetch_sector_news(sector: str = "ALL", count_per_source: int = 5, demo: bool = False) -> dict[str, Any]:
    """Fetch live multi-sector headlines (Geopolitics, Business, Economic, Global, Indian, Crypto)."""
    norm_sector = (sector or "ALL").strip().upper()
    if norm_sector != "ALL" and norm_sector not in SECTOR_NEWS_SOURCES:
        valid = ", ".join(["ALL", *SECTOR_NEWS_SOURCES.keys()])
        raise ValueError(f"Unknown news sector '{sector}'. Choose from: {valid}")

    sectors_to_fetch = list(SECTOR_NEWS_SOURCES.keys()) if norm_sector == "ALL" else [norm_sector]
    collected: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    if demo:
        demo_headlines = {
            "GEOPOLITICS": ("Oil and gold steady as traders weigh global trade tariff headlines", "Commodity desks monitor diplomatic talks and energy supply routes."),
            "BUSINESS": ("Mega-cap tech earnings beat estimates on strong enterprise AI cloud growth", "Institutional guidance points to resilient margin expansion."),
            "ECONOMIC": ("Central bank officials signal data-dependent path ahead of inflation print", "Bond yields stabilize as market prices balanced rate cut odds."),
            "GLOBAL": ("Global equities climb led by semiconductor rally across US and European indices", "Breadth improves as cyclical sectors outperform."),
            "INDIAN": ("NIFTY 50 holds key support on steady domestic inflows and banking gains", "IT and energy heavyweights pace afternoon session recovery."),
            "CRYPTO": ("Bitcoin inflows accelerate as spot ETF demand rebounds", "Layer-1 altcoins track higher alongside rising spot volume."),
        }
        for sec in sectors_to_fetch:
            title, summary = demo_headlines[sec]
            label, score = score_text_sentiment(f"{title}. {summary}")
            collected.append({
                "sector": sec,
                "title": title,
                "summary": summary,
                "publisher": f"{sec.title()} Demo Wire",
                "published_at": "2026-12-02 16:45 UTC",
                "url": "",
                "image_url": "",
                "sentiment_label": label,
                "sentiment_score": score,
            })
    else:
        pairs = [
            (sec, tk_sym)
            for sec in sectors_to_fetch
            for tk_sym in SECTOR_NEWS_SOURCES[sec][:2]
        ]

        def _fetch_pair(pair: tuple[str, str]) -> tuple[str, list[NewsArticle]]:
            sec_name, tk_sym = pair
            parsed_items: list[NewsArticle] = []
            try:
                raw_news = yf.Ticker(tk_sym).get_news(count=count_per_source, tab="news") or []
                for item in raw_news:
                    parsed = _extract_news_item(item)
                    if parsed is not None:
                        parsed_items.append(parsed)
            except Exception:
                return sec_name, []
            return sec_name, parsed_items

        with ThreadPoolExecutor(max_workers=6) as pool:
            fetched_batches = list(pool.map(_fetch_pair, pairs))

        for sec, parsed_items in fetched_batches:
            for parsed in parsed_items:
                key = parsed.title.lower()
                if key in seen_titles:
                    continue
                seen_titles.add(key)
                assigned_sec = _classify_article_sector(parsed.title, parsed.summary, sec)
                row = asdict(parsed)
                row["sector"] = sec if norm_sector != "ALL" else assigned_sec
                collected.append(row)

    # Per-sector sentiment rollup
    sector_summary: dict[str, dict[str, Any]] = {}
    for sec in SECTOR_NEWS_SOURCES:
        sec_items = [a for a in collected if a["sector"] == sec]
        if sec_items:
            avg_s = float(np.mean([a["sentiment_score"] for a in sec_items]))
            cond = "BULLISH" if avg_s >= 0.10 else ("BEARISH" if avg_s <= -0.10 else "NEUTRAL")
        else:
            avg_s, cond = 0.0, "NEUTRAL"
        sector_summary[sec] = {
            "condition": cond,
            "score_pct": round(avg_s * 100.0, 1),
            "count": len(sec_items),
        }

    if norm_sector != "ALL":
        collected = [a for a in collected if a["sector"] == norm_sector]

    collected.sort(key=lambda a: a.get("published_at", ""), reverse=True)
    return {
        "sector": norm_sector,
        "updated_at": pd.Timestamp.now("UTC").strftime("%Y-%m-%d %H:%M:%S UTC"),
        "count": len(collected),
        "sector_summary": sector_summary,
        "articles": collected[:36],
    }


GLOBAL_EARTH_REGIONS: list[dict[str, Any]] = [
    {"id": "INDIA", "country": "India", "flag": "IN", "index_ticker": "^NSEI", "index_name": "NIFTY 50", "lat": 21.0, "lon": 78.0, "news_tickers": ["^NSEI", "RELIANCE.NS", "HDFCBANK.NS"]},
    {"id": "USA", "country": "United States", "flag": "US", "index_ticker": "^GSPC", "index_name": "S&P 500", "lat": 39.0, "lon": -98.0, "news_tickers": ["^GSPC", "NVDA", "AAPL"]},
    {"id": "UK", "country": "United Kingdom", "flag": "UK", "index_ticker": "^FTSE", "index_name": "FTSE 100", "lat": 54.0, "lon": -2.0, "news_tickers": ["^FTSE", "AZN", "HSBC"]},
    {"id": "EUROPE", "country": "Germany / EU", "flag": "EU", "index_ticker": "^GDAXI", "index_name": "DAX 40", "lat": 51.0, "lon": 10.5, "news_tickers": ["^GDAXI", "ASML", "SAP"]},
    {"id": "JAPAN", "country": "Japan", "flag": "JP", "index_ticker": "^N225", "index_name": "Nikkei 225", "lat": 36.2, "lon": 138.2, "news_tickers": ["^N225", "SONY", "TM"]},
    {"id": "CHINA", "country": "China / Hong Kong", "flag": "HK", "index_ticker": "^HSI", "index_name": "Hang Seng", "lat": 22.5, "lon": 114.2, "news_tickers": ["^HSI", "BABA", "TSM"]},
    {"id": "KOREA", "country": "South Korea", "flag": "KR", "index_ticker": "^KS11", "index_name": "KOSPI", "lat": 36.5, "lon": 127.8, "news_tickers": ["^KS11", "EWY", "TSM"]},
    {"id": "AUSTRALIA", "country": "Australia", "flag": "AU", "index_ticker": "^AXJO", "index_name": "ASX 200", "lat": -25.3, "lon": 133.8, "news_tickers": ["^AXJO", "BHP", "AUDUSD=X"]},
    {"id": "MENA_GOLD", "country": "Middle East / Gold-Oil", "flag": "GL", "index_ticker": "GC=F", "index_name": "Gold & Energy", "lat": 25.2, "lon": 55.3, "news_tickers": ["GC=F", "CL=F", "GLD"]},
    {"id": "CRYPTO_HUB", "country": "Global Crypto 24/7", "flag": "CR", "index_ticker": "BTC-USD", "index_name": "Bitcoin Index", "lat": 8.0, "lon": -28.0, "news_tickers": ["BTC-USD", "ETH-USD", "SOL-USD"]},
]


def _classify_boom_status(chg_pct: float) -> str:
    if chg_pct >= 1.0:
        return "BOOMING"
    if chg_pct >= 0.2:
        return "BULLISH"
    if chg_pct <= -1.0:
        return "SELLOFF"
    if chg_pct <= -0.2:
        return "COOLING"
    return "FLAT"


def fetch_global_earth_pulse(country_id: str = "INDIA", demo: bool = False) -> dict[str, Any]:
    """Fetch live global market performance per region + country photo news."""
    from concurrent.futures import ThreadPoolExecutor

    norm_country = (country_id or "INDIA").strip().upper()
    region_ids = {r["id"] for r in GLOBAL_EARTH_REGIONS}
    if norm_country not in region_ids:
        norm_country = "INDIA"

    def _fetch_region_quote(reg: dict[str, Any], idx: int) -> dict[str, Any]:
        if demo:
            chg = round(1.85 - idx * 0.35, 2)
            px = round(1000.0 + idx * 450.0, 2)
            return {
                **reg,
                "price": px,
                "change_pct": chg,
                "status": _classify_boom_status(chg),
            }
        try:
            quote_data = fetch_recent_quote(reg["index_ticker"])
            if quote_data is not None:
                last_px, chg = quote_data
                return {
                    **reg,
                    "price": round(last_px, 2),
                    "change_pct": round(chg, 2),
                    "status": _classify_boom_status(chg),
                }
        except Exception:
            pass
        return {**reg, "price": None, "change_pct": 0.0, "status": "FLAT"}

    with ThreadPoolExecutor(max_workers=5) as pool:
        regions = list(pool.map(lambda pair: _fetch_region_quote(pair[1], pair[0]), enumerate(GLOBAL_EARTH_REGIONS)))

    booming_ranked = sorted(regions, key=lambda r: r["change_pct"], reverse=True)
    selected_region = next((r for r in regions if r["id"] == norm_country), regions[0])

    # Country-specific photo news
    country_articles: list[dict[str, Any]] = []
    if demo:
        for i, tk in enumerate(selected_region["news_tickers"][:2]):
            title = f"{selected_region['country']} ({selected_region['index_name']}) market update on {tk}"
            summary = f"Institutional flows and macro positioning shape today's session in {selected_region['country']}."
            lbl, sc = score_text_sentiment(title)
            country_articles.append({
                "title": title,
                "summary": summary,
                "publisher": f"{selected_region['country']} Markets Wire",
                "published_at": "2026-12-07 16:30 UTC",
                "url": "",
                "image_url": "",
                "sentiment_label": lbl,
                "sentiment_score": sc,
            })
    else:
        seen: set[str] = set()
        for tk_sym in selected_region["news_tickers"]:
            try:
                raw_news = yf.Ticker(tk_sym).get_news(count=6, tab="news") or []
                for item in raw_news:
                    parsed = _extract_news_item(item)
                    if parsed is None or parsed.title.lower() in seen:
                        continue
                    seen.add(parsed.title.lower())
                    country_articles.append(asdict(parsed))
            except Exception:
                continue
        # Prioritize articles with real photos first while keeping freshness
        country_articles.sort(key=lambda a: (1 if a.get("image_url") else 0, a.get("published_at", "")), reverse=True)

    return {
        "updated_at": pd.Timestamp.now("UTC").strftime("%Y-%m-%d %H:%M:%S UTC"),
        "selected_country": selected_region,
        "regions": regions,
        "booming_leaderboard": booming_ranked[:5],
        "photo_news": country_articles[:12],
    }


def _compute_max_drawdown_pct(equity: np.ndarray) -> float:
    if len(equity) == 0:
        return 0.0
    running_max = np.maximum.accumulate(equity)
    dd = (equity / np.where(running_max == 0.0, 1.0, running_max)) - 1.0
    return float(np.min(dd) * 100.0)


def _compute_sharpe(returns: np.ndarray, horizon: int, interval: str, is_24x7: bool) -> float:
    if len(returns) < 10:
        return 0.0
    std = float(np.std(returns, ddof=1))
    if std <= 1e-12:
        return 0.0
    table = BARS_PER_YEAR_24X7 if is_24x7 else BARS_PER_YEAR_EQUITY
    bars_yr = table.get(interval, 252.0) / max(1, horizon)
    return float((np.mean(returns) / std) * math.sqrt(bars_yr))


def _compute_factor_snapshot(ohlcv: pd.DataFrame, interval: str, is_24x7: bool) -> dict[str, Any]:
    close = ohlcv["Close"]
    high = ohlcv["High"]
    low = ohlcv["Low"]
    volume = ohlcv["Volume"]

    ema9 = float(close.ewm(span=9, adjust=False).mean().iloc[-1])
    ema21 = float(close.ewm(span=21, adjust=False).mean().iloc[-1])
    sma20 = float(close.rolling(20).mean().iloc[-1])
    sma50 = float(close.rolling(50).mean().iloc[-1])
    sma200_series = close.rolling(200).mean()
    sma200 = float(sma200_series.iloc[-1]) if pd.notna(sma200_series.iloc[-1]) else sma50
    last_close = float(close.iloc[-1])

    delta = close.diff()
    gain = delta.clip(lower=0.0).ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    loss = (-delta).clip(lower=0.0).ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    rs = float(gain.iloc[-1] / loss.iloc[-1]) if float(loss.iloc[-1]) > 0 else 100.0
    rsi14 = float(100.0 - (100.0 / (1.0 + rs)))

    low14 = float(low.rolling(14).min().iloc[-1])
    high14 = float(high.rolling(14).max().iloc[-1])
    stoch_k = ((last_close - low14) / (high14 - low14) * 100.0) if high14 > low14 else 50.0

    adx_s, plus_di_s, minus_di_s = _compute_adx(high, low, close, window=14)
    adx14 = float(adx_s.iloc[-1])
    di_plus = float(plus_di_s.iloc[-1])
    di_minus = float(minus_di_s.iloc[-1])

    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    macd_sig = macd.ewm(span=9, adjust=False).mean()
    macd_hist = float(macd.iloc[-1] - macd_sig.iloc[-1])

    prev_close = close.shift(1)
    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    atr14 = float(tr.rolling(14).mean().iloc[-1])
    atr14_pct = (atr14 / last_close * 100.0) if last_close > 0 else 0.0

    std20 = float(close.rolling(20).std().iloc[-1])
    bb_pos = ((last_close - (sma20 - 2.0 * std20)) / (4.0 * std20) * 100.0) if std20 > 0 else 50.0
    bb_width_pct = ((4.0 * std20) / sma20 * 100.0) if sma20 > 0 else 0.0

    table = BARS_PER_YEAR_24X7 if is_24x7 else BARS_PER_YEAR_EQUITY
    bars_yr = table.get(interval, 252.0)
    vol20_ann = float(close.pct_change().rolling(20).std().iloc[-1] * math.sqrt(bars_yr) * 100.0)

    has_vol = bool((volume > 0).sum() > 30 and float(volume.rolling(20).mean().iloc[-1]) > 0)
    vol_ratio = float(volume.iloc[-1] / volume.rolling(20).mean().iloc[-1]) if has_vol else 1.0
    if has_vol:
        tp = (high + low + close) / 3.0
        vwap20 = float((tp * volume).rolling(20).sum().iloc[-1] / volume.rolling(20).sum().iloc[-1])
    else:
        vwap20 = sma20
    dist_vwap_pct = ((last_close / vwap20) - 1.0) * 100.0 if vwap20 > 0 else 0.0

    if last_close > sma50 and ema9 > ema21 and sma20 > sma50:
        trend_regime = "BULLISH TREND"
    elif last_close < sma50 and ema9 < ema21 and sma20 < sma50:
        trend_regime = "BEARISH TREND"
    else:
        trend_regime = "SIDEWAYS / TRANSITION"

    return {
        "trend_regime": trend_regime,
        "ema9": round(ema9, 4),
        "ema21": round(ema21, 4),
        "sma20": round(sma20, 4),
        "sma50": round(sma50, 4),
        "sma200": round(sma200, 4),
        "vwap20": round(vwap20, 4),
        "dist_vwap_pct": round(dist_vwap_pct, 2),
        "dist_sma20_pct": round((last_close / sma20 - 1.0) * 100.0, 2),
        "dist_sma50_pct": round((last_close / sma50 - 1.0) * 100.0, 2),
        "rsi14": round(rsi14, 1),
        "stoch_k": round(stoch_k, 1),
        "adx14": round(adx14, 1),
        "di_plus": round(di_plus, 1),
        "di_minus": round(di_minus, 1),
        "macd_impulse": "POSITIVE" if macd_hist > 0 else "NEGATIVE",
        "macd_hist_pct": round((macd_hist / last_close) * 100.0, 3) if last_close > 0 else 0.0,
        "atr14": round(atr14, 4),
        "atr14_pct": round(atr14_pct, 2),
        "bb_pos_pct": round(float(np.clip(bb_pos, 0.0, 100.0)), 1),
        "bb_width_pct": round(bb_width_pct, 2),
        "ann_volatility_pct": round(vol20_ann, 1),
        "volume_ratio_20d": round(vol_ratio, 2),
    }


def _simulate_oos_trade_markers(
    ohlcv: pd.DataFrame,
    oos_ts_list: list[pd.Timestamp],
    oos_pred: np.ndarray,
    oos_conf: np.ndarray,
    horizon: int,
    conf_threshold: float,
    round_trip_cost: float,
    interval: str,
) -> list[dict[str, Any]]:
    """Simulate realistic non-overlapping OOS Buy & Short entry/exit signals on visible chart bars."""
    if len(oos_ts_list) == 0:
        return []

    visible_start = ohlcv.index[max(0, len(ohlcv) - 220)]
    close_s = ohlcv["Close"]
    high_s = ohlcv["High"]
    low_s = ohlcv["Low"]
    prev_c = close_s.shift(1)
    tr = pd.concat([high_s - low_s, (high_s - prev_c).abs(), (low_s - prev_c).abs()], axis=1).max(axis=1)
    atr_s = tr.rolling(14).mean().ffill().bfill()

    oos_map: dict[pd.Timestamp, tuple[int, float]] = {
        ts: (int(oos_pred[i]), float(oos_conf[i]))
        for i, ts in enumerate(oos_ts_list)
        if ts >= visible_start
    }

    trades: list[dict[str, Any]] = []
    idx_list = list(ohlcv.index)
    i = 0
    max_hold = max(1, horizon)
    while i < len(idx_list) - 1:
        ts = idx_list[i]
        sig = oos_map.get(ts)
        if sig is None:
            i += 1
            continue
        pred_dir, conf = sig
        if conf < conf_threshold:
            i += 1
            continue

        side = "BUY" if pred_dir == 1 else "SHORT"
        entry_px = float(close_s.iloc[i])
        atr_val = max(float(atr_s.iloc[i]) * math.sqrt(max_hold), entry_px * 0.002)
        sl_dist = 1.5 * atr_val
        tp_dist = 2.25 * atr_val

        sl_px = entry_px - sl_dist if side == "BUY" else entry_px + sl_dist
        tp_px = entry_px + tp_dist if side == "BUY" else entry_px - tp_dist

        exit_idx = min(len(idx_list) - 1, i + max_hold)
        exit_px = float(close_s.iloc[exit_idx])
        exit_reason = "TIME EXIT"

        for j in range(i + 1, min(len(idx_list), i + max_hold + 1)):
            bar_hi = float(high_s.iloc[j])
            bar_lo = float(low_s.iloc[j])
            if side == "BUY":
                if bar_lo <= sl_px:
                    exit_idx, exit_px, exit_reason = j, sl_px, "SL HIT"
                    break
                if bar_hi >= tp_px:
                    exit_idx, exit_px, exit_reason = j, tp_px, "TP HIT"
                    break
            else:
                if bar_hi >= sl_px:
                    exit_idx, exit_px, exit_reason = j, sl_px, "SL HIT"
                    break
                if bar_lo <= tp_px:
                    exit_idx, exit_px, exit_reason = j, tp_px, "TP HIT"
                    break

        gross_ret = (exit_px / entry_px - 1.0) if side == "BUY" else (1.0 - exit_px / entry_px)
        net_ret = gross_ret - round_trip_cost
        trades.append(
            {
                "side": side,
                "entry_date": _format_bar_ts(ts, interval),
                "entry_price": round(entry_px, 4),
                "exit_date": _format_bar_ts(idx_list[exit_idx], interval),
                "exit_price": round(exit_px, 4),
                "exit_reason": exit_reason,
                "confidence_pct": round(conf * 100.0, 1),
                "net_pnl_pct": round(net_ret * 100.0, 2),
            }
        )
        i = exit_idx + 1

    return trades[-25:]


CONCRETE_STRATEGIES: tuple[str, ...] = (
    "CRYPTO_TREND_PRO",
    "CONFLUENCE_TREND_MOMENTUM",
    "MEAN_REVERSION_VWAP_RSI",
    "BREAKOUT_VOLATILITY_SQUEEZE",
)

QUANT_STRATEGIES = {
    "AUTO_BEST",
    *CONCRETE_STRATEGIES,
}


def _compute_supertrend(
    ohlcv: pd.DataFrame, period: int = 14, mult: float = 3.0
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Compute causal Wilder-ATR SuperTrend direction (+1/-1), lower/upper bands, and ATR."""
    h = ohlcv["High"].to_numpy(dtype=float)
    l = ohlcv["Low"].to_numpy(dtype=float)
    c = ohlcv["Close"].to_numpy(dtype=float)
    hl2 = (h + l) / 2.0
    prev_c = ohlcv["Close"].shift(1)
    tr = pd.concat(
        [ohlcv["High"] - ohlcv["Low"], (ohlcv["High"] - prev_c).abs(), (ohlcv["Low"] - prev_c).abs()],
        axis=1,
    ).max(axis=1)
    atr = tr.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean().bfill().to_numpy(dtype=float)
    upper = hl2 + mult * atr
    lower = hl2 - mult * atr
    st_dir = np.ones(len(c), dtype=int)
    f_up = upper.copy()
    f_lo = lower.copy()
    for i in range(max(1, period), len(c)):
        f_up[i] = upper[i] if (upper[i] < f_up[i - 1] or c[i - 1] > f_up[i - 1]) else f_up[i - 1]
        f_lo[i] = lower[i] if (lower[i] > f_lo[i - 1] or c[i - 1] < f_lo[i - 1]) else f_lo[i - 1]
        if st_dir[i - 1] == 1:
            st_dir[i] = -1 if c[i] < f_lo[i] else 1
        else:
            st_dir[i] = 1 if c[i] > f_up[i] else -1
    return st_dir, f_lo, f_up, atr


def _run_strategy_backtest(
    ohlcv: pd.DataFrame,
    oos_ts_list: list[pd.Timestamp],
    oos_p_up: np.ndarray,
    strategy: str,
    round_trip_cost: float,
    interval: str,
    is_24x7: bool,
    is_crypto: bool,
) -> dict[str, Any]:
    """Simulate the selected strategy chronologically across unseen OOS bars with slippage & vol-targeting."""
    norm_strat = strategy.strip().upper()
    if norm_strat not in QUANT_STRATEGIES:
        norm_strat = "CRYPTO_TREND_PRO"

    close_s = ohlcv["Close"]
    high_s = ohlcv["High"]
    low_s = ohlcv["Low"]
    vol_s = ohlcv["Volume"]

    c = close_s.to_numpy(dtype=float)
    h = high_s.to_numpy(dtype=float)
    l = low_s.to_numpy(dtype=float)

    ema20 = close_s.ewm(span=20, adjust=False).mean().to_numpy(dtype=float)
    ema50 = close_s.ewm(span=50, adjust=False).mean().to_numpy(dtype=float)
    sma20 = close_s.rolling(20).mean().bfill().to_numpy(dtype=float)
    sma200 = close_s.rolling(200).mean().bfill().to_numpy(dtype=float)
    std20 = close_s.rolling(20).std().bfill().to_numpy(dtype=float)
    bb_upper = sma20 + 2.0 * std20
    bb_lower = sma20 - 2.0 * std20
    bb_width = np.where(sma20 > 0, (4.0 * std20) / sma20, 0.0)
    bb_width_med = pd.Series(bb_width, index=ohlcv.index).rolling(50).median().bfill().to_numpy(dtype=float)
    bb_pos = np.where(std20 > 0, (c - bb_lower) / np.maximum(4.0 * std20, 1e-9), 0.5)

    adx_s, dip_s, dim_s = _compute_adx(high_s, low_s, close_s, window=14)
    adx_v = adx_s.to_numpy(dtype=float)
    dip_v = dip_s.to_numpy(dtype=float)
    dim_v = dim_s.to_numpy(dtype=float)

    delta = close_s.diff()
    gain = delta.clip(lower=0.0).ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    loss = (-delta).clip(lower=0.0).ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    rs = gain / loss.replace(0.0, np.nan)
    rsi_v = (100.0 - (100.0 / (1.0 + rs))).where(loss > 0.0, np.where(gain > 0.0, 100.0, 50.0)).fillna(50.0).to_numpy(dtype=float)

    st_dir, _, _, atr = _compute_supertrend(ohlcv, period=14, mult=3.0)
    hi20_prev = high_s.shift(1).rolling(20).max().bfill().to_numpy(dtype=float)
    lo20_prev = low_s.shift(1).rolling(20).min().bfill().to_numpy(dtype=float)
    hi10_prev = high_s.shift(1).rolling(10).max().bfill().to_numpy(dtype=float)
    lo10_prev = low_s.shift(1).rolling(10).min().bfill().to_numpy(dtype=float)

    has_vol = bool((vol_s > 0).sum() > 30)
    if has_vol:
        vol_sma20 = vol_s.rolling(20).mean().replace(0.0, np.nan)
        vol_ratio_v = (vol_s / vol_sma20).fillna(1.0).to_numpy(dtype=float)
    else:
        vol_ratio_v = np.ones(len(c), dtype=float)

    table = BARS_PER_YEAR_24X7 if is_24x7 else BARS_PER_YEAR_EQUITY
    bars_yr = table.get(interval, 252.0)
    ret1 = close_s.pct_change().fillna(0.0).to_numpy(dtype=float)
    roll_vol = pd.Series(ret1).rolling(20).std().bfill().to_numpy(dtype=float) * math.sqrt(bars_yr)
    target_vol = 0.45 if is_crypto else 0.25

    p_up_map: dict[pd.Timestamp, float] = {ts: float(oos_p_up[idx]) for idx, ts in enumerate(oos_ts_list)}
    oos_start_ts = oos_ts_list[0] if oos_ts_list else ohlcv.index[0]
    visible_start = ohlcv.index[max(0, len(ohlcv) - 220)]
    idx_list = list(ohlcv.index)

    start_bar = next((k for k, ts in enumerate(idx_list) if ts >= oos_start_ts), 60)
    start_bar = max(60, start_bar)

    # Track Long/Short (ls) + Long/Cash Spot (lf) + Gross + Buy&Hold
    pos_ls = 0
    entry_ls = 0.0
    entry_idx_ls = 0
    trail_ls = 0.0
    entry_atr_ls = 0.0
    bars_held_ls = 0

    pos_lf = 0
    trail_lf = 0.0
    entry_lf = 0.0
    entry_atr_lf = 0.0
    bars_held_lf = 0

    ls_rets: list[float] = []
    gross_rets: list[float] = []
    lf_rets: list[float] = []
    bh_rets: list[float] = []
    eq_dates: list[str] = []

    completed_pnls: list[float] = []
    trade_markers: list[dict[str, Any]] = []

    def _entry_signals(i: int, p_up_val: float) -> tuple[bool, bool]:
        if norm_strat == "CRYPTO_TREND_PRO":
            long_ok = (
                c[i] > ema50[i] and ema20[i] > ema50[i]
                and adx_v[i] >= 18.0 and dip_v[i] > dim_v[i]
                and c[i] >= hi20_prev[i] and p_up_val >= 0.44
            )
            short_ok = (
                c[i] < ema50[i] and ema20[i] < ema50[i]
                and adx_v[i] >= 20.0 and dim_v[i] > dip_v[i]
                and c[i] <= lo20_prev[i] and (1.0 - p_up_val) >= 0.44
            )
            return long_ok, short_ok
        if norm_strat == "CONFLUENCE_TREND_MOMENTUM":
            long_ok = st_dir[i] == 1 and c[i] > ema50[i] and ema20[i] > ema50[i] and adx_v[i] >= 18.0 and p_up_val >= 0.48
            short_ok = st_dir[i] == -1 and c[i] < ema50[i] and ema20[i] < ema50[i] and adx_v[i] >= 20.0 and (1.0 - p_up_val) >= 0.48
            return long_ok, short_ok
        if norm_strat == "MEAN_REVERSION_VWAP_RSI":
            trend_floor = sma200[i] if len(c) >= 200 else ema50[i]
            long_ok = c[i] > trend_floor and (rsi_v[i] <= 35.0 or bb_pos[i] <= 0.15) and p_up_val >= 0.46
            short_ok = c[i] < ema50[i] and (rsi_v[i] >= 68.0 or bb_pos[i] >= 0.88) and (1.0 - p_up_val) >= 0.46
            return long_ok, short_ok
        # BREAKOUT_VOLATILITY_SQUEEZE
        sq_window = bb_width[max(0, i - 3): i + 1]
        med_window = bb_width_med[max(0, i - 3): i + 1]
        in_squeeze = bool(np.any(sq_window <= med_window))
        vol_ok = vol_ratio_v[i] >= 1.1 or adx_v[i] >= 18.0
        long_ok = in_squeeze and c[i] > bb_upper[i] and vol_ok and p_up_val >= 0.48
        short_ok = in_squeeze and c[i] < bb_lower[i] and vol_ok and (1.0 - p_up_val) >= 0.48
        return long_ok, short_ok

    def _should_exit(i: int, pos: int, entry_px: float, trail_px: float, entry_atr_val: float, held: int) -> tuple[bool, float, str]:
        if norm_strat == "CRYPTO_TREND_PRO":
            if pos == 1:
                new_trail = max(trail_px, h[i - 1] - 2.6 * atr[i - 1])
                if c[i] < new_trail:
                    return True, new_trail, "CHANDELIER SL"
                if c[i] < lo10_prev[i] or ema20[i] < ema50[i]:
                    return True, new_trail, "TREND EXIT"
                return False, new_trail, ""
            new_trail = min(trail_px, l[i - 1] + 2.6 * atr[i - 1])
            if c[i] > new_trail:
                return True, new_trail, "CHANDELIER SL"
            if c[i] > hi10_prev[i] or ema20[i] > ema50[i]:
                return True, new_trail, "TREND EXIT"
            return False, new_trail, ""
        if norm_strat == "CONFLUENCE_TREND_MOMENTUM":
            if pos == 1 and (st_dir[i] == -1 or c[i] < ema50[i]):
                return True, trail_px, "SUPERTREND EXIT"
            if pos == -1 and (st_dir[i] == 1 or c[i] > ema50[i]):
                return True, trail_px, "SUPERTREND EXIT"
            return False, trail_px, ""
        if norm_strat == "MEAN_REVERSION_VWAP_RSI":
            if pos == 1:
                if c[i] >= sma20[i]:
                    return True, trail_px, "TP HIT"
                if c[i] <= entry_px - 2.0 * entry_atr_val:
                    return True, trail_px, "SL HIT"
                if held >= 15:
                    return True, trail_px, "TIME EXIT"
                return False, trail_px, ""
            if c[i] <= sma20[i]:
                return True, trail_px, "TP HIT"
            if c[i] >= entry_px + 2.0 * entry_atr_val:
                return True, trail_px, "SL HIT"
            if held >= 15:
                return True, trail_px, "TIME EXIT"
            return False, trail_px, ""
        # BREAKOUT_VOLATILITY_SQUEEZE
        if pos == 1:
            new_trail = max(trail_px, h[i - 1] - 2.2 * atr[i - 1])
            if c[i] < new_trail or c[i] < sma20[i]:
                return True, new_trail, "BREAKOUT EXIT"
            return False, new_trail, ""
        new_trail = min(trail_px, l[i - 1] + 2.2 * atr[i - 1])
        if c[i] > new_trail or c[i] > sma20[i]:
            return True, new_trail, "BREAKOUT EXIT"
        return False, new_trail, ""

    for i in range(start_bar, len(idx_list)):
        ts = idx_list[i]
        p_up_val = p_up_map.get(ts, 0.5)
        scale = float(np.clip(target_vol / max(roll_vol[i - 1], 0.12), 0.30, 1.0))

        # 1. Long/Short state machine
        g_ret = 0.0
        n_ret = 0.0
        if pos_ls != 0:
            bars_held_ls += 1
            raw_r = ret1[i] if pos_ls == 1 else -ret1[i]
            g_ret = scale * raw_r
            n_ret = g_ret
            do_exit, new_trail, reason = _should_exit(i, pos_ls, entry_ls, trail_ls, entry_atr_ls, bars_held_ls)
            trail_ls = new_trail
            if do_exit:
                n_ret -= scale * (round_trip_cost / 2.0)
                trade_pnl = ((c[i] / entry_ls - 1.0) if pos_ls == 1 else (1.0 - c[i] / entry_ls)) - round_trip_cost
                completed_pnls.append(trade_pnl)
                if ts >= visible_start or idx_list[entry_idx_ls] >= visible_start:
                    trade_markers.append({
                        "side": "BUY" if pos_ls == 1 else "SHORT",
                        "entry_date": _format_bar_ts(idx_list[entry_idx_ls], interval),
                        "entry_price": round(entry_ls, 4),
                        "exit_date": _format_bar_ts(ts, interval),
                        "exit_price": round(float(c[i]), 4),
                        "exit_reason": reason,
                        "confidence_pct": round(max(p_up_val, 1.0 - p_up_val) * 100.0, 1),
                        "net_pnl_pct": round(trade_pnl * 100.0, 2),
                    })
                pos_ls = 0
                bars_held_ls = 0
        else:
            long_ok, short_ok = _entry_signals(i, p_up_val)
            if long_ok:
                pos_ls = 1
                entry_ls = float(c[i])
                entry_idx_ls = i
                entry_atr_ls = float(atr[i])
                trail_ls = entry_ls - 2.6 * entry_atr_ls
                bars_held_ls = 0
                n_ret -= scale * (round_trip_cost / 2.0)
            elif short_ok:
                pos_ls = -1
                entry_ls = float(c[i])
                entry_idx_ls = i
                entry_atr_ls = float(atr[i])
                trail_ls = entry_ls + 2.6 * entry_atr_ls
                bars_held_ls = 0
                n_ret -= scale * (round_trip_cost / 2.0)

        # 2. Long/Cash Spot state machine (for CoinDCX Spot & Long-Only)
        lf_ret = 0.0
        if pos_lf == 1:
            bars_held_lf += 1
            lf_ret = scale * ret1[i]
            do_exit_lf, new_trail_lf, _ = _should_exit(i, 1, entry_lf, trail_lf, entry_atr_lf, bars_held_lf)
            trail_lf = new_trail_lf
            if do_exit_lf:
                lf_ret -= scale * (round_trip_cost / 2.0)
                pos_lf = 0
                bars_held_lf = 0
        else:
            long_ok, _ = _entry_signals(i, p_up_val)
            if long_ok:
                pos_lf = 1
                entry_lf = float(c[i])
                entry_atr_lf = float(atr[i])
                trail_lf = entry_lf - 2.6 * entry_atr_lf
                bars_held_lf = 0
                lf_ret -= scale * (round_trip_cost / 2.0)

        ls_rets.append(n_ret)
        gross_rets.append(g_ret)
        lf_rets.append(lf_ret)
        bh_rets.append(ret1[i])
        eq_dates.append(_format_bar_ts(ts, interval))

    # Record open active signal if still in a position at the final bar
    active_position = "LONG" if pos_ls == 1 else ("SHORT" if pos_ls == -1 else "FLAT")

    ls_arr = np.asarray(ls_rets, dtype=float) if ls_rets else np.zeros(1)
    gross_arr = np.asarray(gross_rets, dtype=float) if gross_rets else np.zeros(1)
    lf_arr = np.asarray(lf_rets, dtype=float) if lf_rets else np.zeros(1)
    bh_arr = np.asarray(bh_rets, dtype=float) if bh_rets else np.zeros(1)

    ls_equity = np.cumprod(1.0 + np.clip(ls_arr, -0.5, 0.5))
    gross_equity = np.cumprod(1.0 + np.clip(gross_arr, -0.5, 0.5))
    lf_equity = np.cumprod(1.0 + np.clip(lf_arr, -0.5, 0.5))
    bh_equity = np.cumprod(1.0 + np.clip(bh_arr, -0.5, 0.5))

    t_arr = np.asarray(completed_pnls, dtype=float)
    trade_count = len(t_arr)
    strat_win_pct = float(np.mean(t_arr > 0) * 100.0) if trade_count > 0 else None
    avg_win_pct = float(np.mean(t_arr[t_arr > 0]) * 100.0) if np.any(t_arr > 0) else 0.0
    avg_loss_pct = float(np.mean(t_arr[t_arr <= 0]) * 100.0) if np.any(t_arr <= 0) else 0.0
    payoff_ratio = round(abs(avg_win_pct / avg_loss_pct), 2) if abs(avg_loss_pct) > 1e-6 else (2.5 if avg_win_pct > 0 else 0.0)

    gp = float(np.sum(ls_arr[ls_arr > 0]))
    gl = float(abs(np.sum(ls_arr[ls_arr < 0])))
    profit_factor = round(gp / gl, 2) if gl > 1e-9 else (1.0 if gp == 0.0 else 9.99)

    stride = max(1, len(eq_dates) // 180)
    eq_indices = list(range(0, len(eq_dates), stride))
    if eq_indices and eq_indices[-1] != len(eq_dates) - 1:
        eq_indices.append(len(eq_dates) - 1)

    equity_curve = [
        {
            "date": eq_dates[k],
            "strategy_pct": round((float(ls_equity[k]) - 1.0) * 100.0, 2),
            "gross_pct": round((float(gross_equity[k]) - 1.0) * 100.0, 2),
            "long_flat_pct": round((float(lf_equity[k]) - 1.0) * 100.0, 2),
            "buy_hold_pct": round((float(bh_equity[k]) - 1.0) * 100.0, 2),
        }
        for k in eq_indices
    ]

    return {
        "strategy_trades": trade_count,
        "strategy_win_pct": round(strat_win_pct, 1) if strat_win_pct is not None else None,
        "avg_win_pct": round(avg_win_pct, 2),
        "avg_loss_pct": round(avg_loss_pct, 2),
        "payoff_ratio": payoff_ratio,
        "profit_factor": profit_factor,
        "sharpe_ratio": round(_compute_sharpe(ls_arr, 1, interval, is_24x7), 2),
        "max_drawdown_pct": round(_compute_max_drawdown_pct(ls_equity), 1),
        "ls_cum_ret_pct": round((float(ls_equity[-1]) - 1.0) * 100.0, 1),
        "gross_cum_ret_pct": round((float(gross_equity[-1]) - 1.0) * 100.0, 1),
        "lf_cum_ret_pct": round((float(lf_equity[-1]) - 1.0) * 100.0, 1),
        "bh_cum_ret_pct": round((float(bh_equity[-1]) - 1.0) * 100.0, 1),
        "active_position": active_position,
        "trade_signals": trade_markers[-25:],
        "equity_curve": equity_curve,
    }

TV_EXACT_MAP: dict[str, str] = {
    "^NSEI": "NSE:NIFTY",
    "^BSESN": "BSE:SENSEX",
    "^NSEBANK": "NSE:BANKNIFTY",
    "^GSPC": "SP:SPX",
    "^IXIC": "NASDAQ:IXIC",
    "^DJI": "DJ:DJI",
    "GC=F": "OANDA:XAUUSD",
    "SI=F": "OANDA:XAGUSD",
    "GLD": "AMEX:GLD",
    "SLV": "AMEX:SLV",
    "CL=F": "TVC:USOIL",
    "BZ=F": "TVC:UKOIL",
    "NG=F": "TVC:NATURALGAS",
    "HG=F": "COMEX:HG1!",
    "USDINR=X": "FX_IDC:USDINR",
    "EURINR=X": "FX_IDC:EURINR",
    "EURUSD=X": "FX:EURUSD",
    "GBPUSD=X": "FX:GBPUSD",
    "USDJPY=X": "FX:USDJPY",
    "AUDUSD=X": "FX:AUDUSD",
    "DX-Y.NYB": "TVC:DXY",
    "BRK-B": "NYSE:BRK.B",
}


def map_to_tradingview_symbol(ticker: str) -> str:
    """Convert Yahoo Finance ticker into a TradingView chart symbol."""
    up = ticker.strip().upper()
    if up in TV_EXACT_MAP:
        return TV_EXACT_MAP[up]
    if up.endswith(".NS"):
        return f"NSE:{up[:-3]}"
    if up.endswith(".BO"):
        return f"BSE:{up[:-3]}"
    if up.endswith("-USD"):
        return f"BINANCE:{up[:-4]}USDT"
    if up.endswith("=X"):
        return f"FX:{up[:-2]}"
    return up


def _build_trade_plan(
    direction: str,
    predicted_win_pct: float,
    expected_move_pct: float,
    last_close: float,
    horizon: int,
    factors: dict[str, Any],
    oos_win_pct: float,
    high_conf_win_pct: float | None,
    news: dict[str, Any],
    round_trip_cost_pct: float,
    capital: float,
    conf_threshold: float,
    risk_pct: float = 1.0,
    strategy: str = "AUTO_BEST",
    strategy_stats: dict[str, Any] | None = None,
    is_crypto: bool = False,
    interval: str = "1d",
    auto_selected: bool = False,
    strategy_comparison: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate institutional quant strategy rules + anti-noise ATR/Quarter-Kelly risk management."""
    norm_strat = strategy.strip().upper()
    if norm_strat not in CONCRETE_STRATEGIES:
        norm_strat = "CRYPTO_TREND_PRO"

    stats = strategy_stats or {}
    strat_trades = int(stats.get("strategy_trades", 0) or 0)
    strat_win = stats.get("strategy_win_pct")
    strat_payoff = float(stats.get("payoff_ratio", 0.0) or 0.0)
    strat_pf = float(stats.get("profit_factor", 1.0) or 1.0)
    strat_ls_ret = float(stats.get("ls_cum_ret_pct", 0.0) or 0.0)
    strat_lf_ret = float(stats.get("lf_cum_ret_pct", 0.0) or 0.0)
    active_pos = str(stats.get("active_position", "FLAT")).upper()

    # Align trade side to the winning strategy's active position (prevents counter-trend coin flips)
    if active_pos == "LONG":
        is_buy = True
    elif active_pos == "SHORT":
        is_buy = False
    else:
        is_buy = direction == "UP"

    # Realistic anti-noise Stop Loss & achievable TP1/TP2 based on timeframe
    is_intraday = interval in {"1m", "3m", "5m", "15m", "1h"}
    atr_step = max(float(factors["atr14"]) * math.sqrt(max(1, horizon)), last_close * 0.002)
    if is_intraday:
        sl_mult = 2.4
        min_sl_pct = 0.0065 if is_crypto else 0.0035
        sl_dist = max(sl_mult * atr_step, last_close * min_sl_pct)
        tp1_dist = sl_dist * 1.35
        tp2_dist = sl_dist * 2.5
    else:
        sl_mult = 2.5 if is_crypto else 1.8
        min_sl_pct = 0.015 if is_crypto else 0.008
        sl_dist = max(sl_mult * atr_step, last_close * min_sl_pct)
        tp1_dist = sl_dist * 1.5
        tp2_dist = sl_dist * 2.8

    if is_buy:
        stop_loss = max(0.0001, last_close - sl_dist)
        tp1 = last_close + tp1_dist
        tp2 = last_close + tp2_dist
    else:
        stop_loss = last_close + sl_dist
        tp1 = max(0.0001, last_close - tp1_dist)
        tp2 = max(0.0001, last_close - tp2_dist)

    risk_per_unit = max(1e-9, abs(last_close - stop_loss))
    safe_risk_pct = float(np.clip(risk_pct, 0.25, 5.0))
    risk_amount = capital * (safe_risk_pct / 100.0)
    raw_units = risk_amount / risk_per_unit

    # Quarter-Kelly sizing check based on strategy expectancy & payoff ratio
    if strat_trades >= 3 and strat_win is not None and strat_payoff > 0:
        win_prob = float(strat_win) / 100.0
        kelly_rr = max(0.5, strat_payoff)
    else:
        win_prob = (high_conf_win_pct if high_conf_win_pct is not None else oos_win_pct) / 100.0
        kelly_rr = tp1_dist / sl_dist
    rr1 = tp1_dist / sl_dist
    full_kelly = win_prob - ((1.0 - win_prob) / max(0.5, kelly_rr))
    quarter_kelly_pct = round(float(np.clip(full_kelly * 0.25 * 100.0, 0.0, 25.0)), 1)

    # 6 Institutional Expectancy & Regime Checks ("Reason to Trade / Wait")
    checks: list[dict[str, str]] = []
    min_conf_pct = conf_threshold * 100.0
    ema_bull = factors["ema9"] >= factors["ema21"]
    sma_bull = factors["sma20"] >= factors["sma50"]
    di_bull = factors["di_plus"] >= factors["di_minus"]
    adx_val = factors["adx14"]
    rsi = factors["rsi14"]
    bb_pos = factors["bb_pos_pct"]
    vol_ratio = factors["volume_ratio_20d"]
    pos_match = (is_buy and active_pos == "LONG") or ((not is_buy) and active_pos == "SHORT")

    # 1. Strategy Signal & Regime Alignment
    if norm_strat == "CRYPTO_TREND_PRO":
        regime_ok = (
            (last_close > factors["sma50"] and sma_bull and ema_bull and adx_val >= 18.0 and di_bull)
            if is_buy
            else (last_close < factors["sma50"] and (not sma_bull) and (not ema_bull) and adx_val >= 20.0 and (not di_bull))
        )
        c1_pass = bool(pos_match or regime_ok)
        checks.append({
            "rule": "Strategy Signal & Regime",
            "status": "PASS" if c1_pass else ("WARN" if (ema_bull == is_buy or adx_val >= 18.0) else "FAIL"),
            "detail": f"Pos: {active_pos} | ADX {adx_val} | Close vs SMA50 {factors['dist_sma50_pct']:+.2f}%.",
        })
    elif norm_strat == "MEAN_REVERSION_VWAP_RSI":
        reversion_ok = (bb_pos <= 42.0 or factors["dist_vwap_pct"] <= 0.0) if is_buy else (bb_pos >= 58.0 or factors["dist_vwap_pct"] >= 0.0)
        c1_pass = bool(pos_match or reversion_ok)
        checks.append({
            "rule": "VWAP / BB Mean Reversion",
            "status": "PASS" if c1_pass else "WARN",
            "detail": f"Pos: {active_pos} | BB %B {bb_pos}% | VWAP dist {factors['dist_vwap_pct']:+.2f}% | RSI {rsi}.",
        })
    elif norm_strat == "BREAKOUT_VOLATILITY_SQUEEZE":
        mom_aligned = ema_bull if is_buy else (not ema_bull)
        vol_ok = vol_ratio >= 1.0 or adx_val >= 18.0
        c1_pass = bool(pos_match or (mom_aligned and vol_ok))
        checks.append({
            "rule": "Volatility Squeeze & Vol",
            "status": "PASS" if c1_pass else ("WARN" if mom_aligned or vol_ok else "FAIL"),
            "detail": f"Pos: {active_pos} | Vol {vol_ratio}x | BB Width {factors['bb_width_pct']}% | ADX {adx_val}.",
        })
    else:
        aligned = (ema_bull or di_bull) if is_buy else ((not ema_bull) or (not di_bull))
        c1_pass = bool(pos_match or (adx_val >= 14.0 and aligned))
        checks.append({
            "rule": "Trend & ADX Regime",
            "status": "PASS" if c1_pass else ("WARN" if adx_val >= 14.0 or aligned else "FAIL"),
            "detail": f"Pos: {active_pos} | ADX {adx_val} | EMA9 {'>' if ema_bull else '<'} EMA21 | VWAP dist {factors['dist_vwap_pct']:+.2f}%.",
        })

    # 2. Strategy Net Expectancy & Profit Factor
    if strat_trades >= 3:
        net_pos = (strat_ls_ret > 0.0) or (strat_lf_ret > 0.0)
        c2_pass = (strat_pf >= 1.08) and net_pos
        c2_status = "PASS" if c2_pass else "FAIL"
        c2_detail = f"Net PF {strat_pf:.2f} | L/S {strat_ls_ret:+.1f}% | Spot {strat_lf_ret:+.1f}% across {strat_trades} trades (needs PF ≥ 1.08 & positive return)."
    else:
        c2_pass = True
        c2_status = "WARN"
        c2_detail = f"Only {strat_trades} closed swing trades in window (PF {strat_pf:.2f}; needs >=3 for full expectancy proof)."
    checks.append({
        "rule": "Strategy Net Expectancy",
        "status": c2_status,
        "detail": c2_detail,
    })

    # 3. ML Meta-Filter & OOS Accuracy
    eff_oos = high_conf_win_pct if high_conf_win_pct is not None else oos_win_pct
    c3_pass = predicted_win_pct >= min_conf_pct and eff_oos >= 48.0
    checks.append({
        "rule": "ML Meta-Filter",
        "status": "PASS" if c3_pass else ("WARN" if predicted_win_pct >= 50.0 else "FAIL"),
        "detail": f"Ensemble prob {predicted_win_pct:.1f}% (threshold {min_conf_pct:.0f}%), OOS bar accuracy {eff_oos:.1f}%.",
    })

    # 4. Net Expected Move > Slippage Cost
    abs_move = abs(expected_move_pct)
    c4_pass = abs_move > (round_trip_cost_pct * 1.5)
    checks.append({
        "rule": "Slippage Clearance",
        "status": "PASS" if c4_pass else "FAIL",
        "detail": f"Expected move {abs_move:.2f}% vs {round_trip_cost_pct:.2f}% round-trip slippage/fee.",
    })

    # 5. Oscillator Exhaustion Guard
    c5_pass = (rsi <= 76.0) if is_buy else (rsi >= 24.0)
    checks.append({
        "rule": "RSI Exhaustion Guard",
        "status": "PASS" if c5_pass else "FAIL",
        "detail": f"RSI(14) at {rsi} ({'safe zone' if c5_pass else 'overextended — avoid chasing'}).",
    })

    # 6. Live News Confluence
    news_score = news["score_pct"]
    news_conflict = (is_buy and news_score <= -20.0) or ((not is_buy) and news_score >= 20.0)
    c6_pass = not news_conflict
    checks.append({
        "rule": "News Sentiment",
        "status": "FAIL" if news_conflict else ("PASS" if news["condition"] != "NEUTRAL" else "WARN"),
        "detail": f"News is {news['condition']} ({news_score:+.1f}) — {news['reason']}",
    })

    passed = sum(1 for c in checks if c["status"] == "PASS")
    hard_ok = c1_pass and c2_pass and c4_pass and c5_pass and (not news_conflict)

    auto_note = f" [AUTO-SELECTED: {norm_strat}]" if auto_selected else ""
    if hard_ok and passed >= 4:
        decision = "TAKE BUY" if is_buy else "TAKE SELL SHORT"
        spot_note = (
            " CoinDCX Spot is Long-Only (short signal is for Futures/hedging; Spot stays in Cash)."
            if (is_crypto and not is_buy)
            else ""
        )
        headline = f"{decision}{auto_note} ({passed}/6 checks passed) — Risk capped at {safe_risk_pct:.2f}% with {rr1:.2f}R–{tp2_dist/sl_dist:.2f}R anti-noise targets.{spot_note}"
    else:
        decision = "NO TRADE (WAIT)"
        failed_rules = [c["rule"] for c in checks if c["status"] == "FAIL"]
        why = ", ".join(failed_rules) if failed_rules else "insufficient confluence"
        tip = " Try 1D timeframe or pick a Trade-Ready asset from the Screener." if not c2_pass else ""
        headline = f"NO TRADE{auto_note} ({passed}/6 passed) — Stand aside due to: {why}.{tip}"

    trailing_rule = (
        "Auto-Breakeven Stop at +0.85R; Chandelier 2.6× ATR trailing stop + 10-bar Donchian / EMA(20/50) exit."
        if norm_strat == "CRYPTO_TREND_PRO"
        else "Auto-Breakeven Stop at +0.85R; trail remaining size by 1.5× ATR(14)."
    )

    return {
        "decision": decision,
        "strategy": norm_strat,
        "selected_strategy": norm_strat,
        "requested_strategy": "AUTO_BEST" if auto_selected else norm_strat,
        "auto_selected": auto_selected,
        "side": "BUY" if is_buy else "SHORT",
        "score": f"{passed}/6",
        "passed_checks": passed,
        "total_checks": 6,
        "headline": headline,
        "entry_price": round(last_close, 4),
        "stop_loss": round(stop_loss, 4),
        "take_profit_1": round(tp1, 4),
        "take_profit_2": round(tp2, 4),
        "target_1_pct": round((tp1_dist / last_close) * 100.0, 2) if last_close > 0 else 0.0,
        "target_2_pct": round((tp2_dist / last_close) * 100.0, 2) if last_close > 0 else 0.0,
        "stop_distance_pct": round((sl_dist / last_close) * 100.0, 2) if last_close > 0 else 0.0,
        "risk_reward_1": round(rr1, 2),
        "risk_reward_2": round(tp2_dist / sl_dist, 2),
        "risk_per_trade_pct": round(safe_risk_pct, 2),
        "account_capital": round(capital, 2),
        "risk_amount": round(risk_amount, 2),
        "recommended_units": round(raw_units, 4 if raw_units < 10 else 2),
        "position_value": round(raw_units * last_close, 2),
        "kelly_pct": quarter_kelly_pct,
        "trailing_rule": trailing_rule,
        "reasons": checks,
    }


def analyze_ticker(
    ticker: str,
    market: str | None = None,
    horizon: int = 1,
    period: str | None = None,
    interval: str = "1d",
    slippage_bps: float | None = None,
    capital: float | None = None,
    risk_pct: float = 1.0,
    strategy: str = "AUTO_BEST",
    conf_threshold: float = 0.55,
    fast_mode: bool = False,
    demo: bool = False,
    random_state: int = 42,
) -> dict[str, Any]:
    """Run purged walk-forward backtest, next-move % forecast, trade decision, and news sentiment."""
    clean_ticker = ticker.strip().upper()
    if not clean_ticker:
        raise ValueError("Ticker cannot be empty.")

    news_executor: ThreadPoolExecutor | None = None
    news_future = None
    if not fast_mode and not demo:
        news_executor = ThreadPoolExecutor(max_workers=1)
        news_future = news_executor.submit(fetch_and_score_news, clean_ticker, 12, False, False)

    try:
        norm_interval = normalize_interval(interval)
        effective_period = period or default_period_for_interval(norm_interval)
        resolved_market, display_name = _infer_market_and_name(clean_ticker, market)
        is_24x7 = resolved_market in {"CRYPTO", "FOREX"}
        is_crypto = resolved_market == "CRYPTO"

        cost_bps = float(slippage_bps) if slippage_bps is not None else _default_slippage_bps(resolved_market)
        round_trip_cost = cost_bps / 10_000.0
        acct_capital = float(capital) if capital is not None and capital > 0 else (100_000.0 if resolved_market == "INDIA" else 10_000.0)

        if demo:
            seed = abs(hash(f"{clean_ticker}:{norm_interval}")) % 10_000
            if norm_interval == "1d":
                n_bars = 2500 if effective_period in {"10y", "max"} else (1750 if effective_period == "7y" else 1260)
            else:
                n_bars = 650
            ohlcv = generate_synthetic_ohlcv(seed=seed, n_days=n_bars, start_price=150.0, interval=norm_interval)
        else:
            ohlcv = fetch_ohlcv(clean_ticker, period=effective_period, interval=norm_interval)
            max_bars = 3000 if norm_interval in {"1d", "1wk"} else 1500
            if len(ohlcv) > max_bars:
                ohlcv = ohlcv.tail(max_bars).copy()

        X, y, fwd_ret, latest_row = build_features(ohlcv, horizon=horizon, interval=norm_interval)

        # Purged & embargoed walk-forward splits (gap = horizon + 2) to curb autocorrelation leakage
        embargo_gap = horizon + 2
        effective_splits = 2 if fast_mode else min(5, max(2, len(X) // 120))
        model_factory = build_fast_ensemble if fast_mode else build_ensemble
        tscv = TimeSeriesSplit(n_splits=effective_splits, gap=embargo_gap)

        oos_ts_list: list[pd.Timestamp] = []
        oos_dates: list[str] = []
        oos_true: list[int] = []
        oos_pred: list[int] = []
        oos_p_up: list[float] = []
        oos_conf: list[float] = []
        oos_actual_ret: list[float] = []

        for train_idx, test_idx in tscv.split(X):
            y_train = y.iloc[train_idx]
            if y_train.nunique() < 2 or len(y_train) < 45:
                continue

            clf = model_factory(random_state=random_state)
            clf.fit(X.iloc[train_idx], y_train)
            probs = clf.predict_proba(X.iloc[test_idx])
            classes = list(clf.classes_)
            p_up_fold = probs[:, classes.index(1)]
            preds_fold = (p_up_fold >= 0.5).astype(int)
            conf_fold = np.maximum(p_up_fold, 1.0 - p_up_fold)

            for i, tidx in enumerate(test_idx):
                ts = X.index[tidx]
                oos_ts_list.append(ts)
                oos_dates.append(_format_bar_ts(ts, norm_interval))
                oos_true.append(int(y.iloc[tidx]))
                oos_pred.append(int(preds_fold[i]))
                oos_p_up.append(float(p_up_fold[i]))
                oos_conf.append(float(conf_fold[i]))
                oos_actual_ret.append(float(fwd_ret.iloc[tidx]))

        if not oos_true:
            raise ValueError(f"Insufficient historical diversity to evaluate {clean_ticker} ({norm_interval}).")

        y_true_arr = np.asarray(oos_true, dtype=int)
        y_pred_arr = np.asarray(oos_pred, dtype=int)
        conf_arr = np.asarray(oos_conf, dtype=float)
        actual_ret_arr = np.asarray(oos_actual_ret, dtype=float)

        total_trades = len(y_true_arr)
        wins_mask = y_true_arr == y_pred_arr
        winning_trades = int(np.sum(wins_mask))
        losing_trades = total_trades - winning_trades
        oos_win_pct = float(accuracy_score(y_true_arr, y_pred_arr) * 100.0)

        high_mask = conf_arr >= conf_threshold
        high_conf_trades = int(np.sum(high_mask))
        high_conf_win_pct = (
            float(accuracy_score(y_true_arr[high_mask], y_pred_arr[high_mask]) * 100.0)
            if high_conf_trades > 0
            else None
        )

        up_mask = y_pred_arr == 1
        down_mask = y_pred_arr == 0
        up_win_pct = float(accuracy_score(y_true_arr[up_mask], y_pred_arr[up_mask]) * 100.0) if np.any(up_mask) else None
        down_win_pct = float(accuracy_score(y_true_arr[down_mask], y_pred_arr[down_mask]) * 100.0) if np.any(down_mask) else None
        baseline_up_pct = float(np.mean(y_true_arr == 1) * 100.0)

        oos_p_up_arr = np.asarray(oos_p_up, dtype=float)
        bt_by_strategy: dict[str, dict[str, Any]] = {}
        strategy_comparison: list[dict[str, Any]] = []
        for cand in CONCRETE_STRATEGIES:
            cand_bt = _run_strategy_backtest(
                ohlcv=ohlcv,
                oos_ts_list=oos_ts_list,
                oos_p_up=oos_p_up_arr,
                strategy=cand,
                round_trip_cost=round_trip_cost,
                interval=norm_interval,
                is_24x7=is_24x7,
                is_crypto=is_crypto,
            )
            bt_by_strategy[cand] = cand_bt
            pf = float(cand_bt["profit_factor"])
            sharpe = float(cand_bt["sharpe_ratio"])
            ls_ret = float(cand_bt["ls_cum_ret_pct"])
            lf_ret = float(cand_bt["lf_cum_ret_pct"])
            max_dd = float(cand_bt["max_drawdown_pct"])
            tr_cnt = int(cand_bt["strategy_trades"])
            score = (
                (pf - 1.0) * 45.0
                + sharpe * 14.0
                + float(np.clip(ls_ret, -40.0, 120.0)) * 0.22
                + float(np.clip(lf_ret, -40.0, 120.0)) * 0.12
                - abs(max_dd) * 0.25
            )
            if tr_cnt < 3:
                score -= 25.0
            if pf < 1.05 or (ls_ret <= 0.0 and lf_ret <= 0.0):
                score -= 30.0
            strategy_comparison.append({
                "strategy": cand,
                "score": round(score, 2),
                "profit_factor": pf,
                "sharpe_ratio": sharpe,
                "ls_cum_ret_pct": ls_ret,
                "lf_cum_ret_pct": lf_ret,
                "max_drawdown_pct": max_dd,
                "strategy_trades": tr_cnt,
                "strategy_win_pct": cand_bt["strategy_win_pct"],
                "payoff_ratio": cand_bt["payoff_ratio"],
                "active_position": cand_bt["active_position"],
                "profitable": bool(tr_cnt >= 3 and pf >= 1.08 and (ls_ret > 0.0 or lf_ret > 0.0)),
            })

        strategy_comparison.sort(key=lambda row: row["score"], reverse=True)
        req_strat = (strategy or "AUTO_BEST").strip().upper()
        if req_strat == "AUTO_BEST" or req_strat not in bt_by_strategy:
            resolved_strategy = strategy_comparison[0]["strategy"]
            auto_selected = req_strat == "AUTO_BEST"
        else:
            resolved_strategy = req_strat
            auto_selected = False

        for row in strategy_comparison:
            row["selected"] = row["strategy"] == resolved_strategy

        bt = bt_by_strategy[resolved_strategy]

        final_clf = model_factory(random_state=random_state)
        final_clf.fit(X, y)
        live_probs = final_clf.predict_proba(latest_row)[0]
        live_classes = list(final_clf.classes_)
        p_up = float(live_probs[live_classes.index(1)])
        p_down = float(live_probs[live_classes.index(0)])

        direction = "UP" if p_up >= 0.5 else "DOWN"
        predicted_win_pct = max(p_up, p_down) * 100.0

        final_reg = Pipeline([("scaler", StandardScaler()), ("ridge", Ridge(alpha=30.0))])
        final_reg.fit(X, fwd_ret.clip(-0.12, 0.12))
        ridge_expected_ret = float(final_reg.predict(latest_row)[0])

        dir_sign = 1.0 if direction == "UP" else -1.0
        median_abs_move = float(np.median(np.abs(actual_ret_arr)))
        conviction_edge = max(0.05, (max(p_up, p_down) - 0.5) * 2.0)
        empirical_move = dir_sign * median_abs_move * (0.65 + 0.85 * conviction_edge)
        if np.sign(ridge_expected_ret) == dir_sign:
            expected_move = 0.5 * ridge_expected_ret + 0.5 * empirical_move
        else:
            expected_move = empirical_move
        expected_move = float(np.clip(expected_move, -0.15, 0.15))

        as_of_ts = latest_row.index[-1]
        as_of_date = _format_bar_ts(as_of_ts, norm_interval)
        last_close = float(ohlcv.loc[as_of_ts, "Close"])
        prev_bar_close = float(ohlcv["Close"].iloc[-2]) if len(ohlcv) >= 2 else last_close
        daily_change_pct = ((last_close / prev_bar_close) - 1.0) * 100.0 if prev_bar_close > 0 else 0.0

        factors = _compute_factor_snapshot(ohlcv, interval=norm_interval, is_24x7=is_24x7)
        atr_band = (factors["atr14_pct"] / 100.0) * math.sqrt(horizon)
        target_price = last_close * (1.0 + expected_move)
        target_low = last_close * (1.0 + expected_move - atr_band)
        target_high = last_close * (1.0 + expected_move + atr_band)

        if fast_mode:
            news = fetch_and_score_news(clean_ticker, count=12, demo=demo, cache_only=not demo)
        elif news_future is not None:
            try:
                news = news_future.result(timeout=12)
            except Exception:
                news = {
                    "condition": "NEUTRAL",
                    "score_pct": 0.0,
                    "article_count": 0,
                    "bullish_count": 0,
                    "bearish_count": 0,
                    "neutral_count": 0,
                    "reason": "Live ticker news timed out; proceeding with price & strategy signals.",
                    "articles": [],
                }
        else:
            news = fetch_and_score_news(clean_ticker, count=12, demo=True)
    finally:
        if news_executor is not None:
            news_executor.shutdown(wait=False)
    trade_plan = _build_trade_plan(
        direction=direction,
        predicted_win_pct=predicted_win_pct,
        expected_move_pct=expected_move * 100.0,
        last_close=last_close,
        horizon=horizon,
        factors=factors,
        oos_win_pct=oos_win_pct,
        high_conf_win_pct=high_conf_win_pct,
        news=news,
        round_trip_cost_pct=round_trip_cost * 100.0,
        capital=acct_capital,
        conf_threshold=conf_threshold,
        risk_pct=risk_pct,
        strategy=resolved_strategy,
        strategy_stats=bt,
        is_crypto=is_crypto,
        interval=norm_interval,
        auto_selected=auto_selected,
        strategy_comparison=strategy_comparison,
    )

    if direction == "UP" and news["condition"] == "BULLISH":
        combined_stance = "STRONG BULLISH CONFLUENCE"
    elif direction == "DOWN" and news["condition"] == "BEARISH":
        combined_stance = "STRONG BEARISH CONFLUENCE"
    elif direction == "UP" and news["condition"] == "BEARISH":
        combined_stance = "QUANT UP / NEWS HEADWIND"
    elif direction == "DOWN" and news["condition"] == "BULLISH":
        combined_stance = "QUANT DOWN / NEWS TAILWIND"
    else:
        combined_stance = f"QUANT {direction} ({news['condition']} NEWS)"

    # Chart series with EMA9, EMA21, SMA20, SMA50, Bollinger Bands, VWAP20
    chart_df = ohlcv.copy()
    chart_df["EMA9"] = chart_df["Close"].ewm(span=9, adjust=False).mean()
    chart_df["EMA21"] = chart_df["Close"].ewm(span=21, adjust=False).mean()
    chart_df["SMA20"] = chart_df["Close"].rolling(20).mean()
    chart_df["SMA50"] = chart_df["Close"].rolling(50).mean()
    std20_s = chart_df["Close"].rolling(20).std()
    chart_df["BB_UPPER"] = chart_df["SMA20"] + 2.0 * std20_s
    chart_df["BB_LOWER"] = chart_df["SMA20"] - 2.0 * std20_s
    if (chart_df["Volume"] > 0).sum() > 30:
        tp_s = (chart_df["High"] + chart_df["Low"] + chart_df["Close"]) / 3.0
        chart_df["VWAP20"] = (tp_s * chart_df["Volume"]).rolling(20).sum() / chart_df["Volume"].rolling(20).sum().replace(0.0, np.nan)
    else:
        chart_df["VWAP20"] = chart_df["SMA20"]

    chart_tail = chart_df.tail(260)
    price_series = [
        {
            "date": _format_bar_ts(idx, norm_interval),
            "open": round(float(row["Open"]), 4),
            "high": round(float(row["High"]), 4),
            "low": round(float(row["Low"]), 4),
            "close": round(float(row["Close"]), 4),
            "volume": round(float(row["Volume"]), 2),
            "ema9": round(float(row["EMA9"]), 4) if pd.notna(row["EMA9"]) else None,
            "ema21": round(float(row["EMA21"]), 4) if pd.notna(row["EMA21"]) else None,
            "sma20": round(float(row["SMA20"]), 4) if pd.notna(row["SMA20"]) else None,
            "sma50": round(float(row["SMA50"]), 4) if pd.notna(row["SMA50"]) else None,
            "bb_upper": round(float(row["BB_UPPER"]), 4) if pd.notna(row["BB_UPPER"]) else None,
            "bb_lower": round(float(row["BB_LOWER"]), 4) if pd.notna(row["BB_LOWER"]) else None,
            "vwap": round(float(row["VWAP20"]), 4) if pd.notna(row["VWAP20"]) else None,
        }
        for idx, row in chart_tail.iterrows()
    ]

    trade_signals = bt["trade_signals"]
    equity_curve = bt["equity_curve"]

    from brokers import map_ticker_to_coindcx_pair, map_ticker_to_zerodha_symbol

    z_exch, z_sym = map_ticker_to_zerodha_symbol(clean_ticker)
    return {
        "ticker": clean_ticker,
        "name": display_name,
        "market": resolved_market,
        "tradingview_symbol": map_to_tradingview_symbol(clean_ticker),
        "coindcx_pair": map_ticker_to_coindcx_pair(clean_ticker) if resolved_market == "CRYPTO" else "",
        "zerodha_exchange": z_exch if resolved_market == "INDIA" else "",
        "zerodha_symbol_hint": z_sym if resolved_market == "INDIA" else "",
        "strategy": trade_plan["strategy"],
        "requested_strategy": trade_plan["requested_strategy"],
        "auto_selected": trade_plan["auto_selected"],
        "strategy_comparison": strategy_comparison,
        "as_of_date": as_of_date,
        "last_close": round(last_close, 4),
        "daily_change_pct": round(daily_change_pct, 2),
        "horizon_days": horizon,
        "interval": norm_interval,
        "period": effective_period,
        "slippage_bps": round(cost_bps, 1),
        "demo": demo,
        "combined_stance": combined_stance,
        "trade_plan": trade_plan,
        "trade_signals": trade_signals,
        "prediction": {
            "direction": direction,
            "expected_move_pct": round(expected_move * 100.0, 2),
            "predicted_win_pct": round(predicted_win_pct, 1),
            "p_up_pct": round(p_up * 100.0, 1),
            "p_down_pct": round(p_down * 100.0, 1),
            "target_price": round(target_price, 4),
            "target_low": round(target_low, 4),
            "target_high": round(target_high, 4),
        },
        "backtest_5y": {
            "history_bars": len(ohlcv),
            "oos_trades": total_trades,
            "winning_trades": winning_trades,
            "losing_trades": losing_trades,
            "win_pct": round(oos_win_pct, 1),
            "high_conf_win_pct": round(high_conf_win_pct, 1) if high_conf_win_pct is not None else None,
            "high_conf_trades": high_conf_trades,
            "up_win_pct": round(up_win_pct, 1) if up_win_pct is not None else None,
            "down_win_pct": round(down_win_pct, 1) if down_win_pct is not None else None,
            "baseline_up_pct": round(baseline_up_pct, 1),
            "strategy_trades": bt["strategy_trades"],
            "strategy_win_pct": bt["strategy_win_pct"],
            "avg_win_pct": bt["avg_win_pct"],
            "avg_loss_pct": bt["avg_loss_pct"],
            "payoff_ratio": bt["payoff_ratio"],
            "active_signal": bt["active_position"],
            "strategy_cum_ret_pct": bt["ls_cum_ret_pct"],
            "gross_cum_ret_pct": bt["gross_cum_ret_pct"],
            "long_flat_cum_ret_pct": bt["lf_cum_ret_pct"],
            "buy_hold_cum_ret_pct": bt["bh_cum_ret_pct"],
            "sharpe_ratio": bt["sharpe_ratio"],
            "profit_factor": bt["profit_factor"],
            "max_drawdown_pct": bt["max_drawdown_pct"],
            "oos_start_date": oos_dates[0],
            "oos_end_date": oos_dates[-1],
        },
        "factors": factors,
        "news": news,
        "price_series": price_series,
        "equity_curve": equity_curve,
    }
