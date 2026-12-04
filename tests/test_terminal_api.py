"""Tests for quant_engine and FastAPI server endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient

from quant_engine import analyze_ticker, score_text_sentiment
from server import app


def test_news_sentiment_scoring() -> None:
    bull_label, bull_score = score_text_sentiment("Bitcoin surges to record high on massive ETF inflows")
    assert bull_label == "BULLISH"
    assert bull_score > 0.15

    bear_label, bear_score = score_text_sentiment("Stock plunges after earnings miss and SEC lawsuit warning")
    assert bear_label == "BEARISH"
    assert bear_score < -0.15

    neg_label, neg_score = score_text_sentiment("Market is not bullish despite mild rebound")
    assert neg_score < bull_score


def test_analyze_ticker_demo_returns_5y_backtest_and_forecast() -> None:
    res = analyze_ticker("BTC-USD", market="CRYPTO", horizon=1, period="5y", demo=True)
    assert res["ticker"] == "BTC-USD"
    assert res["market"] == "CRYPTO"
    pred = res["prediction"]
    assert pred["direction"] in {"UP", "DOWN"}
    assert round(pred["p_up_pct"] + pred["p_down_pct"], 1) == 100.0
    assert pred["target_low"] <= pred["target_price"] <= pred["target_high"]

    bt = res["backtest_5y"]
    assert bt["oos_trades"] > 500
    assert bt["winning_trades"] + bt["losing_trades"] == bt["oos_trades"]
    assert 0.0 <= bt["win_pct"] <= 100.0
    assert len(res["equity_curve"]) > 10
    assert len(res["price_series"]) == 260
    assert res["news"]["condition"] in {"BULLISH", "BEARISH", "NEUTRAL"}


def test_fastapi_endpoints() -> None:
    client = TestClient(app)

    assert client.get("/api/health").json() == {"status": "ok"}

    home = client.get("/")
    assert home.status_code == 200
    assert "QUANT" in home.text

    mkts = client.get("/api/markets").json()
    assert set(mkts["markets"].keys()) == {"INDIA", "NIFTY50", "GLOBAL", "CRYPTO", "FOREX", "METALS"}
    assert len(mkts["markets"]["NIFTY50"]) == 50

    news_all = client.get("/api/news?sector=ALL&demo=true")
    assert news_all.status_code == 200
    news_payload = news_all.json()
    assert set(news_payload["sector_summary"].keys()) == {
        "GEOPOLITICS", "BUSINESS", "ECONOMIC", "GLOBAL", "INDIAN", "CRYPTO",
    }
    assert news_payload["count"] == 6

    ana_risk = client.get("/api/analyze?ticker=BTC-USD&risk_pct=2.0&capital=50000&demo=true")
    assert ana_risk.status_code == 200
    tp = ana_risk.json()["trade_plan"]
    assert tp["risk_per_trade_pct"] == 2.0
    assert tp["risk_amount"] == 1000.0
    assert tp["target_2_pct"] > tp["target_1_pct"] > 0

    strip = client.get("/api/ticker-strip?demo=true").json()
    assert len(strip["items"]) > 0

    ana = client.get("/api/analyze?ticker=RELIANCE.NS&market=INDIA&horizon=1&demo=true")
    assert ana.status_code == 200
    payload = ana.json()
    assert payload["ticker"] == "RELIANCE.NS"
    assert payload["market"] == "INDIA"

    scan = client.get("/api/scan?tickers=^NSEI,NVDA,BTC-USD,GC=F,USDINR=X&horizon=1&interval=15m&demo=true")
    assert scan.status_code == 200
    scan_payload = scan.json()
    assert scan_payload["count"] == 5
    assert scan_payload["interval"] == "15m"
    assert len(scan_payload["items"]) == 5
    for row in scan_payload["items"]:
        assert row["direction"] in {"UP", "DOWN"}
        assert row["trade_decision"] in {"TAKE BUY", "TAKE SELL SHORT", "NO TRADE (WAIT)"}
        assert 0.0 <= row["oos_win_pct"] <= 100.0


def test_intraday_intervals_trade_plan_and_markets() -> None:
    from quant_engine import TERMINAL_MARKETS

    assert {"INDIA", "NIFTY50", "GLOBAL", "CRYPTO", "FOREX", "METALS"}.issubset(set(TERMINAL_MARKETS.keys()))
    assert len(TERMINAL_MARKETS["NIFTY50"]) == 50
    total_assets = sum(len(v) for v in TERMINAL_MARKETS.values())
    assert total_assets >= 100

    for tf in ("1m", "3m", "5m", "15m", "1h", "1d"):
        res = analyze_ticker("GC=F", interval=tf, horizon=1, slippage_bps=5.0, capital=25000.0, demo=True)
        assert res["interval"] == tf
        assert res["market"] == "METALS"
        tp = res["trade_plan"]
        assert tp["decision"] in {"TAKE BUY", "TAKE SELL SHORT", "NO TRADE (WAIT)"}
        assert len(tp["reasons"]) == 6
        assert tp["recommended_units"] > 0
        assert res["backtest_5y"]["strategy_cum_ret_pct"] <= res["backtest_5y"]["gross_cum_ret_pct"] + 0.2
        bar = res["price_series"][-1]
        for key in ("ema9", "ema21", "sma20", "sma50", "bb_upper", "bb_lower", "vwap"):
            assert key in bar
