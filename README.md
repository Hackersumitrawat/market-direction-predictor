# Antigravity Quant Terminal (India · Global · Crypto)

A Bloomberg-style interactive web terminal and Python CLI that predicts next-period **UP / DOWN** direction, **expected % move & target price range**, **5-year purged walk-forward Win %**, and **live news-driven Bullish / Bearish market condition** across:

- **Indian Stocks & Indices:** `^NSEI` (NIFTY 50), `^BSESN` (SENSEX), `RELIANCE.NS`, `TCS.NS`, `HDFCBANK.NS`, `INFY.NS`, `ICICIBANK.NS`, `SBIN.NS`, `TATAMOTORS.NS`
- **Global Markets:** `^GSPC` (S&P 500), `^IXIC` (NASDAQ), `^DJI`, `AAPL`, `MSFT`, `NVDA`, `AMZN`, `GOOGL`, `TSLA`
- **Cryptocurrencies:** `BTC-USD`, `ETH-USD`, `SOL-USD`, `BNB-USD`, `XRP-USD`, `DOGE-USD`

## Launch the Interactive Bloomberg Terminal Web UI

```powershell
cd C:\Users\kavya\.gemini\antigravity\scratch\market-direction-predictor
.\.venv\Scripts\uvicorn.exe server:app --host 127.0.0.1 --port 8000
```

Then open **http://127.0.0.1:8000** in your browser. Click **⚡ SCANNER** in the top bar anytime to scan **India**, **Global**, and **Crypto** watchlists on demand.

## 24/7 Cloud Deployment (Access Anywhere on Mobile, Tablet & Laptop)

This project includes [Dockerfile](Dockerfile), [render.yaml](render.yaml), [railway.json](railway.json), and [Procfile](Procfile) so you can host it 24/7 with a permanent `https://` URL even when your PC is off.

### Option 1: Deploy on Render (Free Tier)
1. Create a GitHub repository (you can upload the files directly in GitHub's web UI—skipping `.venv/`, `__pycache__/`, and `.pytest_cache/`—or push with Git).
2. Sign in to [Render](https://render.com) → **New +** → **Blueprint** (or **Web Service**) → connect your GitHub repo.
3. Render detects `render.yaml` / `Dockerfile` automatically and checks `/api/health`.
4. Once live, open your `https://<your-app>.onrender.com` link on your phone, tablet, or laptop (you can also use **Add to Home Screen** on iOS/Android).
   *(Note: Render's free tier sleeps after 15 minutes of inactivity and wakes up in ~30–60s on the next visit.)*

### Option 2: Deploy on Railway
1. Push/upload this folder to a GitHub repository.
2. Sign in to [Railway](https://railway.com) → **New Project** → **Deploy from GitHub Repo**.
3. Railway detects `railway.json` / `Dockerfile`, builds the container, and gives you a public domain under **Settings → Networking → Generate Domain**.

## CLI Usage

```powershell
cd C:\Users\kavya\.gemini\antigravity\scratch\market-direction-predictor
.\.venv\Scripts\python.exe predictor.py --market all
.\.venv\Scripts\python.exe predictor.py --tickers RELIANCE.NS ^NSEI ^GSPC BTC-USD --horizon 3
```

## Methodology & Metrics

- **Purged Walk-Forward Meta-Ensemble:** Combines `LogisticRegression`, `HistGradientBoostingClassifier`, and `RandomForestClassifier` with a `Ridge` expected-return estimator evaluated across `TimeSeriesSplit(..., gap=horizon)` folds so training targets never overlap test periods.
- **Next Move % & Target Range:** Predicted `horizon`-day % move and ATR-adjusted target band.
- **5-Year OOS Win %:** Exact out-of-sample directional accuracy (`winning_trades / oos_trades`), high-confidence (`>= 55%`) win %, Sharpe ratio, Profit Factor, Max Drawdown %, and cumulative 5-year Strategy vs Buy & Hold equity curve.
- **News Market Condition:** Fetches live headlines from Yahoo Finance and scores financial sentiment into **BULLISH**, **BEARISH**, or **NEUTRAL** with per-article badges and links.

> **Disclaimer:** For educational and quantitative research purposes only—not financial advice.
