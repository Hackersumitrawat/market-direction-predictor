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
    assert len(mkts["markets"]["NIFTY50"]) >= 50
    assert any(x["ticker"] == "SUZLON.NS" for x in mkts["markets"]["NIFTY50"])
    assert any(x["ticker"] == "WLD-USD" for x in mkts["markets"]["CRYPTO"])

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
        assert isinstance(row["strategy_successful"], bool)
        assert row["take_profit_2"] > 0
        assert len(row["reasons"]) == 6

    comm = client.get("/api/scan?market=COMMODITIES&demo=true")
    assert comm.status_code == 200
    comm_payload = comm.json()
    assert "trade_ready_count" in comm_payload
    assert any(r["ticker"] == "CL=F" for r in comm_payload["items"])
    assert any(r["ticker"] == "GC=F" for r in comm_payload["items"])
    for row in comm_payload["items"]:
        assert row["profit_factor"] >= 0.0
        assert row["stop_distance_pct"] > 0.0
        assert row["target_1_pct"] > 0.0
        assert row["target_2_pct"] > row["target_1_pct"]

    act = client.get("/api/scan?market=COMMODITIES&only_actionable=true&demo=true")
    assert act.status_code == 200
    for row in act.json()["items"]:
        assert not row["trade_decision"].startswith("NO TRADE")


def test_intraday_intervals_trade_plan_and_markets() -> None:
    from quant_engine import TERMINAL_MARKETS

    assert {"INDIA", "NIFTY50", "GLOBAL", "CRYPTO", "FOREX", "METALS"}.issubset(set(TERMINAL_MARKETS.keys()))
    assert len(TERMINAL_MARKETS["NIFTY50"]) >= 50
    assert len(TERMINAL_MARKETS["INDIA"]) >= 30
    assert len(TERMINAL_MARKETS["GLOBAL"]) >= 50
    assert len(TERMINAL_MARKETS["CRYPTO"]) >= 20
    total_assets = sum(len(v) for v in TERMINAL_MARKETS.values())
    assert total_assets >= 150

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


def test_brokers_strategies_tv_and_10y_backtest() -> None:
    client = TestClient(app)

    res_10y = analyze_ticker("^NSEI", period="10y", strategy="MEAN_REVERSION_VWAP_RSI", demo=True)
    assert res_10y["tradingview_symbol"] == "NSE:NIFTY"
    assert res_10y["backtest_5y"]["history_bars"] == 2500
    assert res_10y["strategy"] == "MEAN_REVERSION_VWAP_RSI"

    res_pro = analyze_ticker("BTC-USD", market="CRYPTO", period="5y", strategy="CRYPTO_TREND_PRO", demo=True)
    assert res_pro["strategy"] == "CRYPTO_TREND_PRO"
    assert res_pro["trade_plan"]["strategy"] == "CRYPTO_TREND_PRO"
    bt_pro = res_pro["backtest_5y"]
    assert bt_pro["strategy_trades"] >= 0
    assert bt_pro["payoff_ratio"] >= 0.0
    assert bt_pro["strategy_cum_ret_pct"] <= bt_pro["gross_cum_ret_pct"] + 0.2

    res_brk = analyze_ticker("BTC-USD", period="5y", strategy="BREAKOUT_VOLATILITY_SQUEEZE", demo=True)
    assert res_brk["tradingview_symbol"] == "BINANCE:BTCUSDT"
    assert res_brk["coindcx_pair"] == "B-BTC_USDT"
    assert res_brk["strategy"] == "BREAKOUT_VOLATILITY_SQUEEZE"

    st = client.get("/api/brokers/status")
    assert st.status_code == 200
    assert st.json()["paper"]["connected"] is True

    # Safety check: live broker order without confirm_live=True must reject
    blocked = client.post("/api/execute", json={
        "broker": "ZERODHA",
        "ticker": "RELIANCE.NS",
        "side": "BUY",
        "quantity": 10,
        "entry_price": 1350.0,
        "stop_loss": 1330.0,
        "take_profit": 1380.0,
        "confirm_live": False,
    })
    assert blocked.status_code == 400

    # Reset paper account and execute live-tracked paper trade
    client.post("/api/paper/reset", json={"starting_capital": 100000.0})
    sim = client.post("/api/execute", json={
        "broker": "PAPER",
        "ticker": "^NSEI",
        "tradingsymbol": "NIFTY26DECFUT",
        "exchange": "NFO",
        "product": "NRML",
        "side": "BUY",
        "quantity": 25,
        "strategy": "CONFLUENCE_TREND_MOMENTUM",
        "entry_price": 25670.0,
        "stop_loss": 25550.0,
        "take_profit": 25850.0,
        "risk_pct": 1.0,
    })
    assert sim.status_code == 200
    ticket = sim.json()["ticket"]
    assert ticket["status"] == "FILLED (LIVE PAPER)"

    port = client.get("/api/paper/portfolio?refresh=false&demo=true").json()
    assert len(port["open_positions"]) == 1

    closed = client.post("/api/paper/close", json={
        "position_id": ticket["id"],
        "exit_price": 25800.0,
        "demo": True,
    })
    assert closed.status_code == 200
    assert closed.json()["closed"]["realized_pnl"] > 0
    assert closed.json()["portfolio"]["win_pct"] == 100.0

    logs = client.get("/api/executions").json()["items"]
    assert any(item["symbol"] == "NIFTY26DECFUT" for item in logs)

    earth = client.get("/api/global-earth?country=USA&demo=true")
    assert earth.status_code == 200
    ep = earth.json()
    assert ep["selected_country"]["id"] == "USA"
    assert len(ep["regions"]) >= 10
    assert len(ep["booming_leaderboard"]) == 5
    assert len(ep["photo_news"]) >= 1


def test_app_password_and_cloud_broker_safety(monkeypatch) -> None:
    client = TestClient(app)

    # 1. On cloud (RENDER=1) without APP_PASSWORD, live broker credentials & orders are blocked (403)
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    r_cloud = client.post("/api/brokers/credentials", json={"coindcx_api_key": "k", "coindcx_api_secret": "s"})
    assert r_cloud.status_code == 403

    # 2. With APP_PASSWORD set, broker/paper/execute routes reject unauthenticated calls (401)
    monkeypatch.setenv("APP_PASSWORD", "quant-secret-123")
    assert client.get("/api/auth/status").json()["password_required"] is True
    assert client.post("/api/brokers/credentials", json={"coindcx_api_key": "k"}).status_code == 401
    assert client.get("/api/brokers/coindcx/balances").status_code == 401
    assert client.get("/api/paper/portfolio?refresh=false&demo=true").status_code == 401

    # 3. Wrong password rejected; valid password sets cookie and unlocks routes
    bad = client.post("/api/auth/login", json={"password": "wrong"})
    assert bad.status_code == 401

    ok = client.post("/api/auth/login", json={"password": "quant-secret-123"})
    assert ok.status_code == 200
    assert ok.json()["authenticated"] is True
    assert client.get("/api/paper/portfolio?refresh=false&demo=true").status_code == 200

    # Logout re-locks session
    client.post("/api/auth/logout")
    assert client.get("/api/paper/portfolio?refresh=false&demo=true").status_code == 401


def test_fno_strategies_indian_global_and_paper_execution() -> None:
    client = TestClient(app)

    # 1. Indian F&O (NIFTY 50, NFO, Lot 75, 2 Lots)
    in_resp = client.get("/api/fno/strategies?ticker=^NSEI&market=INDIA&expiry_days=7&lots=2&demo=true")
    assert in_resp.status_code == 200
    in_data = in_resp.json()
    assert in_data["spec"]["exchange"] == "NFO"
    assert in_data["spec"]["lot_size"] == 75
    assert in_data["qty"] == 150
    assert len(in_data["strategies"]) == 6
    assert sum(1 for s in in_data["strategies"] if s["recommended"]) == 1
    for s in in_data["strategies"]:
        assert len(s["payoff_curve"]) == 41
        assert "delta" in s["net_greeks"]
        assert "theta_daily" in s["net_greeks"]

    # 2. Global F&O (NVDA, CBOE / CME, Lot 100)
    gl_resp = client.get("/api/fno/strategies?ticker=NVDA&market=GLOBAL&expiry_days=30&lots=1&demo=true")
    assert gl_resp.status_code == 200
    gl_data = gl_resp.json()
    assert gl_data["spec"]["exchange"] == "CBOE / CME"
    assert gl_data["spec"]["lot_size"] == 100
    assert len(gl_data["strategies"]) == 6

    # 3. Live Zerodha NFO without confirm_live=True must reject (400)
    blocked = client.post("/api/fno/execute", json={
        "broker": "ZERODHA",
        "ticker": "^NSEI",
        "market": "INDIA",
        "fno_strategy_id": "IRON_CONDOR",
        "expiry_days": 7,
        "lots": 1,
        "confirm_live": False,
        "demo": True,
    })
    assert blocked.status_code == 400

    # 4. Paper F&O execution & MTM portfolio + close
    client.post("/api/paper/reset", json={"starting_capital": 500000.0})
    ex_in = client.post("/api/fno/execute", json={
        "broker": "PAPER",
        "ticker": "^NSEI",
        "market": "INDIA",
        "fno_strategy_id": "IRON_CONDOR",
        "expiry_days": 7,
        "lots": 1,
        "demo": True,
    })
    assert ex_in.status_code == 200
    t_in = ex_in.json()["ticket"]
    assert t_in["instrument_type"] == "FNO"
    assert len(t_in["legs"]) == 4

    ex_gl = client.post("/api/fno/execute", json={
        "broker": "PAPER",
        "ticker": "NVDA",
        "market": "GLOBAL",
        "fno_strategy_id": "VERTICAL_DEBIT_SPREAD",
        "expiry_days": 30,
        "lots": 1,
        "demo": True,
    })
    assert ex_gl.status_code == 200

    port = client.get("/api/paper/portfolio?refresh=true&demo=true").json()
    assert len(port["open_positions"]) == 2
    assert isinstance(port["unrealized_pnl"], (int, float))

    closed = client.post("/api/paper/close", json={"position_id": t_in["id"], "demo": True})
    assert closed.status_code == 200
    assert len(closed.json()["portfolio"]["open_positions"]) == 1


def test_auto_best_option_chain_and_breakeven_lock() -> None:
    from brokers import _PAPER_STATE, get_paper_portfolio

    client = TestClient(app)

    # 1. AUTO_BEST selects top-ranked strategy from 4 candidates
    auto_res = analyze_ticker("BTC-USD", market="CRYPTO", period="5y", strategy="AUTO_BEST", demo=True)
    assert auto_res["requested_strategy"] == "AUTO_BEST"
    assert auto_res["auto_selected"] is True
    cmp_rows = auto_res["strategy_comparison"]
    assert len(cmp_rows) == 4
    assert auto_res["strategy"] == cmp_rows[0]["strategy"]
    assert cmp_rows[0]["selected"] is True

    # 2. Low-price / intraday F&O call keeps strictly distinct Iron Condor strikes & 7-strike Option Chain
    wld_resp = client.get("/api/fno/strategies?ticker=WLD-USD&market=CRYPTO&interval=5m&expiry_days=7&lots=1&demo=true")
    assert wld_resp.status_code == 200
    wld_data = wld_resp.json()
    assert len(wld_data["option_chain"]) == 7
    assert any(r["is_atm"] for r in wld_data["option_chain"])
    ic = next(s for s in wld_data["strategies"] if s["id"] == "IRON_CONDOR")
    strikes = sorted(leg["strike"] for leg in ic["legs"])
    assert len(set(strikes)) == 4
    assert strikes[0] > 0

    # 3. Paper Trade Auto-Breakeven lock activates at >= +0.85R
    client.post("/api/paper/reset", json={"starting_capital": 100000.0})
    ex = client.post("/api/execute", json={
        "broker": "PAPER",
        "ticker": "AAPL",
        "side": "BUY",
        "quantity": 10,
        "strategy": "AUTO_BEST",
        "entry_price": 100.0,
        "stop_loss": 95.0,
        "take_profit": 110.0,
        "risk_pct": 1.0,
        "demo": True,
    })
    assert ex.status_code == 200
    pos = _PAPER_STATE["open_positions"][0]
    pos["live_price"] = 105.0  # +1.0R (> +0.85R)
    port = get_paper_portfolio(refresh_prices=False, demo=True)
    updated = port["open_positions"][0]
    assert updated["breakeven_locked"] is True
    assert updated["stop_loss"] > updated["entry_price"]
