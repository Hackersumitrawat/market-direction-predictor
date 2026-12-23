const state = {
  markets: {},
  activeSection: "HOME",
  activeMarketTab: "ALL",
  watchlistFilter: "",
  selectedTicker: "^NSEI",
  selectedMarket: "INDIA",
  lastTickerByMarket: {
    INDIA: "^NSEI",
    CRYPTO: "BTC-USD",
    GLOBAL: "NVDA",
    COMMODITIES: "GC=F",
    FOREX: "USDINR=X",
  },
  interval: "1d",
  horizon: 1,
  period: "5y",
  strategy: "AUTO_BEST",
  chartSource: "quant",
  tvKey: "",
  chartFullscreen: false,
  broker: "PAPER",
  brokerStatus: null,
  paperPortfolio: null,
  earthCountry: "INDIA",
  earthData: null,
  earthRotLon: -75,
  earthRotLat: 18,
  earthSpin: true,
  earthPins: [],
  chartBars: 220,
  capital: 10000,
  riskPct: 1.0,
  slippageBps: 4,
  calcMode: "AMOUNT",
  calcAmount: 10000,
  calcRiskPct: 1.0,
  overlays: { ema: true, sma: true, bb: false, vwap: false, signals: true, forecast: true },
  liveAuto: true,
  liveTimer: null,
  chartCountdown: 15,
  isFetchingAnalysis: false,
  lastChartSyncAt: "",
  newsSector: "ALL",
  newsCountdown: 45,
  sectorNews: null,
  data: null,
  screenerMarket: "ALL",
  screenerFilter: "TRADE_READY",
  screenerSort: "ready",
  scanResults: null,
  isScanning: false,
  scanController: null,
  fnoData: null,
  fnoExpiryDays: 7,
  fnoLots: 1,
  fnoSelectedStrategyId: null,
  fnoView: "workbench",
  fnoReqId: 0,
  fnoBroker: "PAPER",
  fnoDeskTicker: "^NSEI",
  fnoDeskMarket: "INDIA",
};

const el = (id) => document.getElementById(id);

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function safeHttpUrl(url) {
  if (!url) return "";
  try {
    const u = new URL(url);
    return u.protocol === "https:" || u.protocol === "http:" ? u.href : "";
  } catch {
    return "";
  }
}

function formatNum(v, decimals = 2) {
  if (v === null || v === undefined || Number.isNaN(v)) return "N/A";
  return Number(v).toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function formatSignedPct(v, decimals = 2) {
  if (v === null || v === undefined || Number.isNaN(v)) return "N/A";
  const n = Number(v);
  return `${n >= 0 ? "+" : ""}${n.toFixed(decimals)}%`;
}

function marketToSection(mkt) {
  const up = (mkt || "").toUpperCase();
  if (up === "METALS" || up === "COMMODITIES") return "COMMODITIES";
  if (up === "NIFTY50") return "INDIA";
  if (["INDIA", "CRYPTO", "GLOBAL", "FOREX"].includes(up)) return up;
  return "GLOBAL";
}

function sectionToApiMarket(sec) {
  const up = (sec || "").toUpperCase();
  return up === "COMMODITIES" ? "METALS" : up;
}

function computePositionMetrics(entry, sl, tp1, tp2, market, ticker, mode, amount, riskPct) {
  const safeEntry = Number(entry) > 0 ? Number(entry) : 0;
  const safeAmount = Number(amount) > 0 ? Number(amount) : 10000;
  const safeRiskPct = Number(riskPct) > 0 ? Number(riskPct) : 1.0;
  const slDist = Math.abs(safeEntry - Number(sl || 0));
  const tp1Dist = Math.abs(Number(tp1 || 0) - safeEntry);
  const tp2Dist = Math.abs(Number(tp2 || 0) - safeEntry);

  let rawQty = 0;
  let wasCapped = false;
  if (safeEntry > 0) {
    if (mode === "RISK") {
      const maxRisk = safeAmount * (safeRiskPct / 100);
      rawQty = slDist > 0 ? maxRisk / slDist : safeAmount / safeEntry;
      const maxAffordable = safeAmount / safeEntry;
      if (rawQty > maxAffordable) {
        rawQty = maxAffordable;
        wasCapped = true;
      }
    } else {
      rawQty = safeAmount / safeEntry;
    }
  }

  const isIndiaEquity = market === "INDIA" && !String(ticker || "").startsWith("^");
  let qty = rawQty;
  if (isIndiaEquity && rawQty >= 1) {
    qty = Math.floor(rawQty);
  } else if (rawQty >= 100) {
    qty = Math.round(rawQty * 100) / 100;
  } else if (rawQty >= 1) {
    qty = Math.round(rawQty * 1000) / 1000;
  } else if (rawQty >= 0.01) {
    qty = Math.round(rawQty * 10000) / 10000;
  } else {
    qty = Math.round(rawQty * 1000000) / 1000000;
  }

  const capitalUsed = qty * safeEntry;
  const slLossAmt = qty * slDist;
  const slLossPct = safeEntry > 0 ? (slDist / safeEntry) * 100 : 0;
  const slCapPct = safeAmount > 0 ? (slLossAmt / safeAmount) * 100 : 0;
  const tp1ProfitAmt = qty * tp1Dist;
  const tp1ProfitPct = safeEntry > 0 ? (tp1Dist / safeEntry) * 100 : 0;
  const tp1CapPct = safeAmount > 0 ? (tp1ProfitAmt / safeAmount) * 100 : 0;
  const tp2ProfitAmt = qty * tp2Dist;
  const tp2ProfitPct = safeEntry > 0 ? (tp2Dist / safeEntry) * 100 : 0;
  const tp2CapPct = safeAmount > 0 ? (tp2ProfitAmt / safeAmount) * 100 : 0;

  return {
    qty,
    wasCapped,
    capitalUsed,
    slLossAmt,
    slLossPct,
    slCapPct,
    tp1ProfitAmt,
    tp1ProfitPct,
    tp1CapPct,
    tp2ProfitAmt,
    tp2ProfitPct,
    tp2CapPct,
  };
}

function updateCalcFormulaHint() {
  const hint = el("calc-formula-hint");
  if (hint) {
    if (state.calcMode === "RISK") {
      hint.textContent = `Qty sized so Stop Loss = ${state.calcRiskPct.toFixed(2)}% of ${formatNum(state.calcAmount, 0)} (capped at full capital)`;
    } else {
      hint.textContent = `Qty = ${formatNum(state.calcAmount, 0)} ÷ Entry Price · Exact SL Loss & TP1/TP2 Profit shown below`;
    }
  }
  const homeCap = el("home-stat-capital");
  if (homeCap) {
    homeCap.textContent = `${formatNum(state.calcAmount, 0)} (${state.calcMode === "RISK" ? `RISK ${state.calcRiskPct}%` : "AMOUNT"})`;
  }
}

const MARKET_SECTION_META = {
  INDIA: { title: "🇮🇳 INDIA & NIFTY 50 TRADING DESK", sub: "NIFTY 50, BankNifty, Suzlon, Reliance & Top NSE Stocks · Zerodha MIS / NFO ready" },
  CRYPTO: { title: "₿ CRYPTO TRADING DESK (24/7)", sub: "BTC, ETH, SOL, BNB, XRP, Worldcoin & Top Coins · CoinDCX Spot Long/Cash + Chandelier ATR" },
  GLOBAL: { title: "🌎 GLOBAL EQUITIES & INDICES DESK", sub: "S&P 500, NASDAQ, NVIDIA, Apple, Microsoft, TSMC & Top 50 Global Blue Chips" },
  COMMODITIES: { title: "🪙 COMMODITIES DESK (METALS & ENERGY)", sub: "Gold, Silver, WTI & Brent Crude Oil, Natural Gas, Copper & Indian Metal ETFs" },
  FOREX: { title: "💱 GLOBAL FOREX & DXY DESK", sub: "USD/INR, EUR/USD, GBP/USD, USD/JPY, AUD/USD & US Dollar Index" },
};

function switchSection(section, opts = {}) {
  const clean = (section || "HOME").toUpperCase();
  state.activeSection = clean;

  document.querySelectorAll("#site-nav [data-section]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.section === clean);
  });

  const isMarket = ["INDIA", "CRYPTO", "GLOBAL", "COMMODITIES", "FOREX"].includes(clean);
  const isFnoDesk = clean === "FNO";
  el("home-view").classList.toggle("hidden", clean !== "HOME");
  el("signals-view").classList.toggle("hidden", clean !== "HOME" && clean !== "SIGNALS");
  el("market-workspace").classList.toggle("hidden", !isMarket);
  if (el("fno-desk-view")) el("fno-desk-view").classList.toggle("hidden", !isFnoDesk);
  el("news-view").classList.toggle("hidden", clean !== "NEWS");
  el("broker-view").classList.toggle("hidden", clean !== "BROKER");

  if (el("toggle-scanner-btn")) {
    el("toggle-scanner-btn").classList.toggle("active", clean === "SIGNALS");
  }

  // Move single shared interactive F&O panel cleanly between Market Workspace & F&O Desk
  const fnoPanel = el("market-fno-panel");
  if (fnoPanel) {
    if (isFnoDesk && el("fno-desk-slot")) {
      el("fno-desk-slot").appendChild(fnoPanel);
    } else if (isMarket && el("market-fno-slot")) {
      el("market-fno-slot").appendChild(fnoPanel);
    }
  }

  if (isMarket) {
    const tabKey = sectionToApiMarket(clean);
    state.activeMarketTab = tabKey;
    document.querySelectorAll("#market-tabs .tab-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.market === tabKey);
    });
    renderWatchlist();

    const meta = MARKET_SECTION_META[clean] || MARKET_SECTION_META.INDIA;
    el("market-section-title").textContent = meta.title;
    el("market-section-subtitle").textContent = meta.sub;

    const targetTicker = state.lastTickerByMarket[clean] || "^NSEI";
    const apiMkt = sectionToApiMarket(clean);
    const needLoad = !opts.skipLoad && (!state.data || marketToSection(state.data.market) !== clean);
    if (needLoad) {
      selectInstrument(targetTicker, apiMkt);
    } else {
      requestAnimationFrame(() => {
        renderActiveChartView();
        drawEquityChart();
        if (state.fnoData) drawFnoPayoffChart(getSelectedFnoStrategy());
      });
      setTimeout(() => {
        if (state.fnoData && state.fnoView === "workbench") drawFnoPayoffChart(getSelectedFnoStrategy());
      }, 65);
    }
  } else if (isFnoDesk) {
    loadFnoStrategies(state.fnoDeskTicker, state.fnoDeskMarket, false);
    setTimeout(() => {
      if (state.fnoData && state.fnoView === "workbench") drawFnoPayoffChart(getSelectedFnoStrategy());
    }, 65);
  } else if (clean === "NEWS") {
    requestAnimationFrame(() => drawEarthGlobe());
  } else if (clean === "BROKER") {
    loadPaperPortfolio(false);
    loadExecutions();
  }

  if ((clean === "HOME" || clean === "SIGNALS") && !state.scanResults) {
    if (clean === "HOME") {
      setTimeout(() => {
        if (!state.scanResults) runTradeScreener(false, false);
      }, 250);
    } else {
      runTradeScreener(false, false);
    }
  }
}

function showToast(title, detail = "", type = "success", actionLabel = null, actionFn = null) {
  const stack = el("toast-stack");
  if (!stack) return;
  const item = document.createElement("div");
  item.className = `toast-item toast-${type}`;
  item.innerHTML = `
    <div class="toast-body">
      <strong>${escapeHtml(title)}</strong>
      ${detail ? `<span>${escapeHtml(detail)}</span>` : ""}
    </div>
    ${actionLabel ? `<button class="toast-action">${escapeHtml(actionLabel)}</button>` : ""}
    <button class="toast-close" aria-label="Dismiss">✕</button>
  `;
  const remove = () => {
    item.classList.add("toast-out");
    setTimeout(() => item.remove(), 220);
  };
  item.querySelector(".toast-close").addEventListener("click", remove);
  if (actionLabel && actionFn) {
    item.querySelector(".toast-action").addEventListener("click", () => {
      actionFn();
      remove();
    });
  }
  stack.appendChild(item);
  setTimeout(remove, 6000);
}

function currencyPrefix(market, ticker) {
  const up = (ticker || "").toUpperCase();
  if (up.startsWith("^") || up.endsWith("=X") || up === "DX-Y.NYB") return "";
  if (market === "INDIA" || up.endsWith(".NS") || up.endsWith(".BO")) return "₹";
  return "$";
}

function updateClock() {
  const now = new Date();
  el("terminal-clock").textContent = now.toLocaleTimeString("en-IN", {
    hour12: false,
    timeZoneName: "short",
  });
}

function setBanner(msg, isError = false) {
  const banner = el("status-banner");
  if (!msg) {
    banner.className = "banner hidden";
    banner.textContent = "";
    return;
  }
  banner.className = isError ? "banner error" : "banner";
  banner.textContent = msg;
}

function renderWatchlist() {
  const container = el("watchlist");
  container.innerHTML = "";
  const marketsToShow = state.activeMarketTab === "ALL"
    ? ["INDIA", "NIFTY50", "GLOBAL", "CRYPTO", "FOREX", "METALS"]
    : [state.activeMarketTab];
  const q = state.watchlistFilter.trim().toUpperCase();
  const seen = new Set();

  let count = 0;
  marketsToShow.forEach((mkt) => {
    const items = state.markets[mkt] || [];
    items.forEach((item) => {
      if (seen.has(item.ticker)) return;
      if (q && !item.ticker.toUpperCase().includes(q) && !item.name.toUpperCase().includes(q)) {
        return;
      }
      seen.add(item.ticker);
      count += 1;
      const badgeMkt = mkt === "NIFTY50" ? "NIFTY50" : mkt;
      const apiMkt = mkt === "NIFTY50" ? "INDIA" : mkt;
      const btn = document.createElement("button");
      btn.className = `watch-item ${item.ticker === state.selectedTicker ? "active" : ""}`;
      btn.innerHTML = `
        <div class="watch-left">
          <span class="watch-ticker">${escapeHtml(item.ticker)}</span>
          <span class="watch-name">${escapeHtml(item.name)}</span>
        </div>
        <span class="watch-mkt">${escapeHtml(badgeMkt)}</span>
      `;
      btn.addEventListener("click", () => selectInstrument(item.ticker, apiMkt));
      container.appendChild(btn);
    });
  });

  if (count === 0) {
    container.innerHTML = `<div class="scanner-empty">No matching ticker. Type any symbol in CMD &gt; above.</div>`;
  }
}

async function loadMarkets() {
  const resp = await fetch("/api/markets");
  const json = await resp.json();
  state.markets = json.markets || {};
  renderWatchlist();
}

async function loadTickerStrip() {
  try {
    const resp = await fetch("/api/ticker-strip");
    const json = await resp.json();
    const items = json.items || [];
    const wrap = el("tape-items");
    if (!items.length) {
      wrap.innerHTML = `<span class="tape-loading">Live pulse unavailable right now</span>`;
      return;
    }
    wrap.innerHTML = "";
    items.forEach((it) => {
      const chip = document.createElement("div");
      chip.className = "tape-chip";
      const cls = it.change_pct >= 0 ? "up-text" : "down-text";
      chip.innerHTML = `
        <span class="tape-sym">${escapeHtml(it.label)}</span>
        <span class="tape-px">${formatNum(it.price, it.price < 10 ? 4 : 2)}</span>
        <span class="${cls}">${formatSignedPct(it.change_pct)}</span>
      `;
      chip.addEventListener("click", () => selectInstrument(it.ticker, it.market, false, true));
      wrap.appendChild(chip);
    });
  } catch {
    el("tape-items").innerHTML = `<span class="tape-loading">Ticker pulse offline</span>`;
  }
}

function liveRefreshSeconds() {
  return ["1m", "3m", "5m", "15m", "1h"].includes(state.interval) ? 15 : 30;
}

function updateLiveAutoBadges() {
  const btn = el("live-auto-btn");
  const lbl = el("live-auto-label");
  if (btn) btn.classList.toggle("live-active", state.liveAuto);
  if (lbl) {
    lbl.textContent = state.liveAuto
      ? `AUTO LIVE: ON (${state.chartCountdown}s)`
      : "AUTO LIVE: OFF";
  }
  const badge = el("chart-live-badge");
  if (badge) {
    if (state.liveAuto) {
      badge.className = "chart-live-badge active";
      const syncTxt = state.lastChartSyncAt ? `SYNCED ${state.lastChartSyncAt} · ` : "";
      badge.innerHTML = `<i class="pulse-dot"></i> LIVE · ${syncTxt}${state.chartCountdown}s`;
    } else {
      badge.className = "chart-live-badge paused";
      badge.innerHTML = `<i class="pulse-dot"></i> PAUSED`;
    }
  }
}

async function selectInstrument(ticker, market = null, refresh = false, openMarketSection = false, silent = false) {
  if (silent && state.isFetchingAnalysis) return;
  state.isFetchingAnalysis = true;
  state.selectedTicker = ticker.trim().toUpperCase();
  if (market) state.selectedMarket = market;
  if (!silent) {
    renderWatchlist();
    setBanner(`Analyzing ${state.selectedTicker} (${state.interval.toUpperCase()}) with purged walk-forward & live news...`);
  }

  try {
    const params = new URLSearchParams({
      ticker: state.selectedTicker,
      horizon: String(state.horizon),
      interval: state.interval,
      period: state.period,
      strategy: state.strategy,
      capital: String(state.capital),
      risk_pct: String(state.riskPct),
      slippage_bps: String(state.slippageBps),
      refresh: refresh ? "true" : "false",
    });
    if (market) params.set("market", market);

    const resp = await fetch(`/api/analyze?${params.toString()}`);
    const payload = await resp.json();
    if (!resp.ok) {
      throw new Error(payload.detail || "Analysis failed");
    }

    state.data = payload;
    state.selectedMarket = payload.market;
    const secKey = marketToSection(payload.market);
    state.lastTickerByMarket[secKey] = payload.ticker;
    state.lastChartSyncAt = new Date().toLocaleTimeString("en-IN", { hour12: false });
    if (!silent) setBanner("");
    if (openMarketSection) {
      switchSection(secKey, { skipLoad: true });
    }
    renderAnalysis(payload);
    updateLiveAutoBadges();
  } catch (err) {
    if (!silent) {
      setBanner(`Error analyzing ${state.selectedTicker} (${state.interval}): ${err.message}`, true);
    }
  } finally {
    state.isFetchingAnalysis = false;
  }
}

function renderAnalysis(d) {
  const pxPrefix = currencyPrefix(d.market, d.ticker);
  const priceDecimals = d.last_close < 10 ? 4 : 2;

  el("asset-market").textContent = d.market;
  el("asset-title").textContent = d.name;
  el("asset-ticker").textContent = d.ticker;
  el("asset-asof").textContent = `${d.interval.toUpperCase()} · AS OF ${d.as_of_date} · ${d.backtest_5y.history_bars} BARS`;
  el("asset-price").textContent = `${pxPrefix}${formatNum(d.last_close, priceDecimals)}`;

  const chgEl = el("asset-change");
  chgEl.textContent = `1-BAR ${formatSignedPct(d.daily_change_pct)}`;
  chgEl.className = `price-chg ${d.daily_change_pct >= 0 ? "cond-bullish" : "cond-bearish"}`;

  const stanceEl = el("combined-stance");
  stanceEl.textContent = d.combined_stance;
  stanceEl.className = `stance-pill ${
    d.combined_stance.includes("BULLISH")
      ? "cond-bullish"
      : d.combined_stance.includes("BEARISH")
      ? "cond-bearish"
      : "cond-neutral"
  }`;

  // Trade Decision & Risk Management Plan
  renderTradePlan(d.trade_plan, pxPrefix, priceDecimals, d.slippage_bps, d.market, d.ticker);
  renderSignalTable(d.trade_signals || [], pxPrefix, priceDecimals);

  // Prediction KPIs
  const p = d.prediction;
  const dirEl = el("pred-direction");
  dirEl.textContent = p.direction === "UP" ? "▲ UP" : "▼ DOWN";
  dirEl.className = `dir-badge ${p.direction === "UP" ? "up" : "down"}`;

  const moveEl = el("pred-move-pct");
  moveEl.textContent = formatSignedPct(p.expected_move_pct);
  moveEl.className = `move-pct ${p.expected_move_pct >= 0 ? "up-text" : "down-text"}`;

  el("pred-target").textContent = `${pxPrefix}${formatNum(p.target_price, priceDecimals)}`;
  el("pred-range").textContent = `${pxPrefix}${formatNum(p.target_low, priceDecimals)} – ${pxPrefix}${formatNum(p.target_high, priceDecimals)}`;

  el("pred-win-pct").textContent = `${p.predicted_win_pct.toFixed(1)}%`;
  el("prob-up-bar").style.width = `${p.p_up_pct}%`;
  el("prob-down-bar").style.width = `${p.p_down_pct}%`;
  el("prob-up-val").textContent = `${p.p_up_pct.toFixed(1)}%`;
  el("prob-down-val").textContent = `${p.p_down_pct.toFixed(1)}%`;

  // OOS Backtest KPIs
  const bt = d.backtest_5y;
  el("oos-win-pct").textContent = `${bt.win_pct.toFixed(1)}%`;
  el("oos-trade-counts").textContent = `${bt.winning_trades} / ${bt.oos_trades} WINS`;
  el("hiconf-win-pct").textContent = bt.high_conf_win_pct !== null
    ? `${bt.high_conf_win_pct.toFixed(1)}% (${bt.high_conf_trades})`
    : "N/A";
  el("base-up-pct").textContent = `${bt.baseline_up_pct.toFixed(1)}%`;

  const stratRetEl = el("strat-ret-pct");
  stratRetEl.textContent = formatSignedPct(bt.strategy_cum_ret_pct, 1);
  stratRetEl.className = `big-metric ${bt.strategy_cum_ret_pct >= 0 ? "up-text" : "down-text"}`;
  const lfPct = bt.long_flat_cum_ret_pct != null ? formatSignedPct(bt.long_flat_cum_ret_pct, 1) : "--";
  el("bh-ret-pct").textContent = `${formatSignedPct(bt.buy_hold_cum_ret_pct, 1)} | Spot ${lfPct}`;
  renderStrategyComparisonBar(d.strategy_comparison || [], d.auto_selected);
  el("bt-sharpe").textContent = bt.sharpe_ratio.toFixed(2);
  el("bt-pf").textContent = bt.profit_factor.toFixed(2);
  el("bt-dd").textContent = `${bt.max_drawdown_pct.toFixed(1)}%`;
  const payoffTxt = bt.payoff_ratio != null ? ` | R:R ${bt.payoff_ratio.toFixed(2)}x (${bt.strategy_trades || 0} tr)` : "";
  el("oos-span-label").textContent = `OOS: ${bt.oos_start_date} → ${bt.oos_end_date}${payoffTxt}`;

  renderFactors(d);
  renderNews(d.news);
  syncExecTicketFromAnalysis(d);
  loadFnoStrategies(d.ticker, d.market, false);
  requestAnimationFrame(() => {
    renderActiveChartView();
    drawEquityChart();
  });
}

function tvIntervalFor(iv) {
  const map = { "1m": "1", "3m": "3", "5m": "5", "15m": "15", "1h": "60", "1d": "D", "1wk": "W" };
  return map[iv] || "D";
}

function renderActiveChartView() {
  const quantWrap = el("quant-chart-wrap");
  const tvWrap = el("tv-chart-wrap");
  quantWrap.classList.toggle("hidden", state.chartSource === "tv");
  tvWrap.classList.toggle("hidden", state.chartSource === "quant");

  if (state.chartSource !== "tv") {
    drawPriceChart();
  }
  if (state.chartSource !== "quant" && state.data) {
    renderTradingViewChart(state.data.tradingview_symbol || state.selectedTicker, state.interval);
  }
}

function renderTradingViewChart(tvSymbol, interval) {
  const key = `${tvSymbol}::${interval}`;
  if (state.tvKey === key && el("tv_chart_container").children.length > 0) {
    return;
  }
  state.tvKey = key;
  const box = el("tv_chart_container");
  box.innerHTML = "";
  if (typeof window.TradingView === "undefined" || !window.TradingView.widget) {
    box.innerHTML = `<div class="scanner-empty">TradingView widget blocked or offline. Use QUANT CHART view.</div>`;
    return;
  }
  new window.TradingView.widget({
    container_id: "tv_chart_container",
    autosize: true,
    symbol: tvSymbol,
    interval: tvIntervalFor(interval),
    timezone: "Asia/Kolkata",
    theme: "dark",
    style: "1",
    locale: "en",
    enable_publishing: false,
    allow_symbol_change: true,
    studies: ["MACD@tv-basicstudies", "RSI@tv-basicstudies", "MASimple@tv-basicstudies"],
  });
}

function syncExecTicketFromAnalysis(d) {
  const tp = d.trade_plan;
  el("exec-side").value = tp.side === "SHORT" ? "SELL" : "BUY";
  el("exec-qty").value = Math.max(0.0001, tp.recommended_units);

  if (state.broker === "COINDCX" || (state.broker === "PAPER" && d.market === "CRYPTO")) {
    el("exec-exchange").value = "COINDCX";
    el("exec-product").value = "SPOT";
    el("exec-symbol").value = d.coindcx_pair || `B-${d.ticker.split("-")[0]}_USDT`;
  } else if (state.broker === "ZERODHA" || (state.broker === "PAPER" && d.market === "INDIA")) {
    el("exec-exchange").value = d.zerodha_exchange || "NSE";
    el("exec-product").value = d.zerodha_exchange === "NFO" ? "NRML" : "MIS";
    el("exec-symbol").value = d.ticker.endsWith(".NS") ? d.ticker.slice(0, -3) : (d.zerodha_symbol_hint || d.ticker);
    if (d.market === "INDIA" && !d.ticker.startsWith("^")) {
      el("exec-qty").value = Math.max(1, Math.round(tp.recommended_units));
    }
  } else {
    el("exec-exchange").value = "NSE";
    el("exec-product").value = "MIS";
    el("exec-symbol").value = d.ticker;
  }
}

function renderTradePlan(tp, pxPrefix, decimals, slippageBps, market = state.selectedMarket, ticker = state.selectedTicker) {
  const badge = el("trade-decision-badge");
  badge.textContent = tp.decision;
  badge.className = `decision-badge ${
    tp.decision === "TAKE BUY" ? "buy" : tp.decision === "TAKE SELL SHORT" ? "short" : "wait"
  }`;

  el("trade-decision-score").textContent = `${tp.score} CONFLUENCE`;
  el("trade-decision-headline").textContent = tp.headline;
  el("trade-trailing-rule").textContent = `RISK RULE: ${tp.trailing_rule}`;

  const isBuy = tp.side === "BUY";
  const sign = isBuy ? "+" : "-";
  if (el("lvl-tp1-label")) el("lvl-tp1-label").textContent = `TARGET 1 (${tp.risk_reward_1}R)`;
  if (el("lvl-tp2-label")) el("lvl-tp2-label").textContent = `TARGET 2 (${tp.risk_reward_2}R)`;
  el("lvl-entry").textContent = `${pxPrefix}${formatNum(tp.entry_price, decimals)}`;
  el("lvl-sl").textContent = `${pxPrefix}${formatNum(tp.stop_loss, decimals)} (-${tp.stop_distance_pct}%)`;
  el("lvl-tp1").textContent = `${pxPrefix}${formatNum(tp.take_profit_1, decimals)} (${sign}${tp.target_1_pct}%)`;
  el("lvl-tp2").textContent = `${pxPrefix}${formatNum(tp.take_profit_2, decimals)} (${sign}${tp.target_2_pct}%)`;
  el("lvl-risk-take").textContent = `${tp.risk_per_trade_pct.toFixed(2)}% (1/4 Kelly ${tp.kelly_pct.toFixed(1)}%)`;

  const pm = computePositionMetrics(
    tp.entry_price,
    tp.stop_loss,
    tp.take_profit_1,
    tp.take_profit_2,
    market,
    ticker,
    state.calcMode,
    state.calcAmount || state.capital,
    state.calcRiskPct || state.riskPct
  );
  const qtyDec = pm.qty >= 10 ? 2 : 4;
  el("lvl-size").textContent = `${formatNum(pm.qty, pm.qty % 1 === 0 ? 0 : qtyDec)} units (${pxPrefix}${formatNum(pm.capitalUsed, 0)} used)`;
  el("slippage-badge").textContent = `SLIPPAGE: ${slippageBps} BPS ROUND-TRIP`;

  const pnlStrip = el("tp-pnl-strip");
  if (pnlStrip) {
    pnlStrip.innerHTML = `
      <span class="pnl-chip">SIZING: <strong>${state.calcMode === "RISK" ? `Risk ${state.calcRiskPct}% of ${pxPrefix}${formatNum(state.calcAmount, 0)}` : `Amount ${pxPrefix}${formatNum(state.calcAmount, 0)}`}</strong></span>
      <span class="pnl-chip">QTY: <strong class="cyan">${formatNum(pm.qty, pm.qty % 1 === 0 ? 0 : qtyDec)}</strong> (${pxPrefix}${formatNum(pm.capitalUsed, 0)} used)</span>
      <span class="pnl-chip">SL LOSS: <strong class="down-text">-${pxPrefix}${formatNum(pm.slLossAmt, 2)} (-${pm.slLossPct.toFixed(2)}%)</strong></span>
      <span class="pnl-chip">TP1 PROFIT: <strong class="up-text">+${pxPrefix}${formatNum(pm.tp1ProfitAmt, 2)} (+${pm.tp1ProfitPct.toFixed(2)}%)</strong></span>
      <span class="pnl-chip">TP2 PROFIT: <strong class="up-text">+${pxPrefix}${formatNum(pm.tp2ProfitAmt, 2)} (+${pm.tp2ProfitPct.toFixed(2)}%)</strong></span>
    `;
  }

  const reasonsWrap = el("reasons-list");
  reasonsWrap.innerHTML = (tp.reasons || []).map((r) => {
    const cls = r.status === "PASS" ? "pass" : r.status === "FAIL" ? "fail" : "warn";
    return `
      <div class="reason-row">
        <span class="rule-pill ${cls}">${escapeHtml(r.status)}</span>
        <span class="rule-name">${escapeHtml(r.rule)}</span>
        <span class="rule-detail">${escapeHtml(r.detail)}</span>
      </div>
    `;
  }).join("");
}

function renderSignalTable(signals, pxPrefix, decimals) {
  const tbody = el("signals-tbody");
  if (!signals.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="scanner-empty">No high-confidence (≥55%) OOS entry signals in recent chart window.</td></tr>`;
    return;
  }
  tbody.innerHTML = [...signals].reverse().map((s) => {
    const sideCls = s.side === "BUY" ? "up" : "down";
    const pnlCls = s.net_pnl_pct >= 0 ? "up-text" : "down-text";
    return `
      <tr>
        <td><span class="scanner-dir ${sideCls}">${s.side === "BUY" ? "▲ BUY" : "▼ SHORT"}</span></td>
        <td>${escapeHtml(s.entry_date)}</td>
        <td>${pxPrefix}${formatNum(s.entry_price, decimals)}</td>
        <td>${pxPrefix}${formatNum(s.exit_price, decimals)}</td>
        <td>${escapeHtml(s.exit_reason)}</td>
        <td class="${pnlCls}">${formatSignedPct(s.net_pnl_pct)}</td>
      </tr>
    `;
  }).join("");
}

function renderFactors(d) {
  const f = d.factors;
  const bt = d.backtest_5y;
  const cells = [
    { k: "TREND REGIME", v: f.trend_regime, cls: f.trend_regime.includes("BULLISH") ? "up-text" : f.trend_regime.includes("BEARISH") ? "down-text" : "amber" },
    { k: "ADX (14) / +DI vs -DI", v: `${f.adx14} (${f.di_plus} / ${f.di_minus})`, cls: f.adx14 >= 20 ? "cyan" : "amber" },
    { k: "RSI (14) / STOCH %K", v: `${f.rsi14} / ${f.stoch_k}`, cls: f.rsi14 > 72 ? "down-text" : f.rsi14 < 28 ? "up-text" : "cyan" },
    { k: "MACD IMPULSE", v: `${f.macd_impulse} (${formatSignedPct(f.macd_hist_pct, 3)})`, cls: f.macd_impulse === "POSITIVE" ? "up-text" : "down-text" },
    { k: "VWAP DIST / SMA50 DIST", v: `${formatSignedPct(f.dist_vwap_pct)} / ${formatSignedPct(f.dist_sma50_pct)}`, cls: f.dist_vwap_pct >= 0 ? "up-text" : "down-text" },
    { k: "BOLLINGER %B / ATR 14", v: `${f.bb_pos_pct}% / ${f.atr14_pct}%`, cls: "amber" },
    { k: "OOS BUY CALL WIN %", v: bt.up_win_pct !== null ? `${bt.up_win_pct.toFixed(1)}%` : "N/A", cls: "up-text" },
    { k: "OOS SHORT CALL WIN %", v: bt.down_win_pct !== null ? `${bt.down_win_pct.toFixed(1)}%` : "N/A", cls: "down-text" },
  ];

  el("factor-grid").innerHTML = cells.map((c) => `
    <div class="factor-cell">
      <div class="factor-k">${c.k}</div>
      <div class="factor-v ${c.cls}">${c.v}</div>
    </div>
  `).join("");
}

function renderNews(news) {
  const badge = el("news-cond-badge");
  badge.textContent = `MARKET CONDITION: ${news.condition}`;
  badge.className = `news-cond-badge ${
    news.condition === "BULLISH" ? "cond-bullish" : news.condition === "BEARISH" ? "cond-bearish" : "cond-neutral"
  }`;

  const scoreEl = el("news-score-val");
  scoreEl.textContent = `${news.score_pct >= 0 ? "+" : ""}${news.score_pct}`;
  scoreEl.className = news.score_pct >= 10 ? "up-text" : news.score_pct <= -10 ? "down-text" : "amber";

  el("news-counts").textContent = `Bullish: ${news.bullish_count} · Bearish: ${news.bearish_count} · Neutral: ${news.neutral_count}`;
  el("news-reason").textContent = news.reason;

  const feed = el("news-feed");
  if (!news.articles || !news.articles.length) {
    feed.innerHTML = `<div class="news-item"><div class="news-snippet">No recent headlines available for this ticker from Yahoo Finance.</div></div>`;
    return;
  }

  feed.innerHTML = news.articles.map((a) => {
    const tagCls = a.sentiment_label === "BULLISH" ? "cond-bullish" : a.sentiment_label === "BEARISH" ? "cond-bearish" : "cond-neutral";
    const safeUrl = safeHttpUrl(a.url);
    const safeTitle = escapeHtml(a.title);
    const safePub = escapeHtml(a.publisher);
    const safePubAt = escapeHtml(a.published_at);
    const safeSummary = escapeHtml(a.summary);
    const titleHtml = safeUrl
      ? `<a class="news-title" href="${safeUrl}" target="_blank" rel="noopener noreferrer">${safeTitle}</a>`
      : `<span class="news-title">${safeTitle}</span>`;
    return `
      <article class="news-item">
        <div class="news-item-top">
          <span class="news-meta">${safePub} · ${safePubAt}</span>
          <span class="sent-tag ${tagCls}">${escapeHtml(a.sentiment_label)} (${a.sentiment_score >= 0 ? "+" : ""}${a.sentiment_score})</span>
        </div>
        ${titleHtml}
        ${safeSummary ? `<p class="news-snippet">${safeSummary}</p>` : ""}
      </article>
    `;
  }).join("");
}

/* Custom Bloomberg Canvas Charts with Entry/Exit Trade Markers & Levels */
function setupHiDpiCanvas(canvas) {
  if (!canvas || !canvas.parentElement) return null;
  const rect = canvas.parentElement.getBoundingClientRect();
  if (rect.width < 20 || rect.height < 20) return null;
  const dpr = window.devicePixelRatio || 1;
  const w = rect.width - 12;
  const h = rect.height - 12;
  canvas.width = Math.max(300, Math.floor(w * dpr));
  canvas.height = Math.max(180, Math.floor(h * dpr));
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { ctx, w, h };
}

function drawPriceChart(hoverIdx = null) {
  if (!state.data || !state.data.price_series.length) return;
  const canvas = el("price-canvas");
  const setup = setupHiDpiCanvas(canvas);
  if (!setup) return;
  const { ctx, w, h } = setup;
  const series = state.data.price_series.slice(-state.chartBars);

  const pad = { top: 16, right: 68, bottom: 24, left: 10 };
  const plotW = w - pad.left - pad.right;
  const plotH = h - pad.top - pad.bottom;

  let minP = Infinity;
  let maxP = -Infinity;
  series.forEach((b) => {
    minP = Math.min(minP, b.low);
    maxP = Math.max(maxP, b.high);
    if (state.overlays.sma) {
      minP = Math.min(minP, b.sma20 ?? b.low, b.sma50 ?? b.low);
      maxP = Math.max(maxP, b.sma20 ?? b.high, b.sma50 ?? b.high);
    }
    if (state.overlays.bb) {
      minP = Math.min(minP, b.bb_lower ?? b.low);
      maxP = Math.max(maxP, b.bb_upper ?? b.high);
    }
  });
  const pred = state.data.prediction;
  const tp = state.data.trade_plan;
  minP = Math.min(minP, pred.target_low);
  maxP = Math.max(maxP, pred.target_high);
  if (tp && tp.decision !== "NO TRADE (WAIT)") {
    minP = Math.min(minP, tp.stop_loss, tp.take_profit_1);
    maxP = Math.max(maxP, tp.stop_loss, tp.take_profit_1);
  }
  const span = Math.max(1e-6, maxP - minP);
  minP -= span * 0.06;
  maxP += span * 0.06;

  const xOf = (i) => pad.left + (i / Math.max(1, series.length)) * (plotW * 0.93);
  const yOf = (p) => pad.top + ((maxP - p) / (maxP - minP)) * plotH;

  ctx.clearRect(0, 0, w, h);

  // Grid + Y axis
  ctx.strokeStyle = "#1a2534";
  ctx.lineWidth = 1;
  ctx.font = "10px JetBrains Mono, monospace";
  ctx.fillStyle = "#7a8da5";
  for (let g = 0; g <= 4; g += 1) {
    const val = minP + ((maxP - minP) * g) / 4;
    const y = yOf(val);
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(w - pad.right, y);
    ctx.stroke();
    ctx.fillText(formatNum(val, val < 10 ? 4 : 2), w - pad.right + 5, y + 3);
  }

  const drawLine = (key, color, width = 1.2, dash = []) => {
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.setLineDash(dash);
    ctx.beginPath();
    let started = false;
    series.forEach((b, i) => {
      if (b[key] === null || b[key] === undefined) return;
      const x = xOf(i);
      const y = yOf(b[key]);
      if (!started) {
        ctx.moveTo(x, y);
        started = true;
      } else {
        ctx.lineTo(x, y);
      }
    });
    ctx.stroke();
    ctx.setLineDash([]);
  };

  if (state.overlays.bb) {
    drawLine("bb_upper", "rgba(139, 155, 176, 0.55)", 1.0, [3, 3]);
    drawLine("bb_lower", "rgba(139, 155, 176, 0.55)", 1.0, [3, 3]);
  }

  // Candlesticks
  const candleW = Math.max(1.5, Math.min(8, (plotW * 0.93) / series.length * 0.65));
  series.forEach((b, i) => {
    const x = xOf(i);
    const up = b.close >= b.open;
    ctx.strokeStyle = up ? "#00e676" : "#ff4d6d";
    ctx.fillStyle = up ? "#00e676" : "#ff4d6d";

    ctx.beginPath();
    ctx.moveTo(x, yOf(b.high));
    ctx.lineTo(x, yOf(b.low));
    ctx.stroke();

    const yOpen = yOf(b.open);
    const yClose = yOf(b.close);
    ctx.fillRect(x - candleW / 2, Math.min(yOpen, yClose), candleW, Math.max(1.5, Math.abs(yClose - yOpen)));
  });

  if (state.overlays.sma) {
    drawLine("sma20", "#00d2ff", 1.3);
    drawLine("sma50", "#ff9f1c", 1.3);
  }
  if (state.overlays.ema) {
    drawLine("ema9", "#69f0ae", 1.15);
    drawLine("ema21", "#f4c430", 1.15);
  }
  if (state.overlays.vwap) {
    drawLine("vwap", "#c77dff", 1.3, [5, 3]);
  }

  // Historical OOS Buy / Sell Short Entry & Exit Markers on Chart
  if (state.overlays.signals && state.data.trade_signals) {
    const dateIdx = new Map(series.map((b, idx) => [b.date, idx]));
    state.data.trade_signals.forEach((sig) => {
      const eIdx = dateIdx.get(sig.entry_date);
      if (eIdx !== undefined) {
        const b = series[eIdx];
        const x = xOf(eIdx);
        if (sig.side === "BUY") {
          const y = Math.min(h - pad.bottom - 16, yOf(b.low) + 14);
          ctx.fillStyle = "#00e676";
          ctx.beginPath();
          ctx.moveTo(x, y - 8);
          ctx.lineTo(x - 5.5, y + 2);
          ctx.lineTo(x + 5.5, y + 2);
          ctx.closePath();
          ctx.fill();
          ctx.font = "bold 9px JetBrains Mono, monospace";
          ctx.fillText("BUY", x - 9, y + 12);
        } else {
          const y = Math.max(pad.top + 16, yOf(b.high) - 14);
          ctx.fillStyle = "#ff4d6d";
          ctx.beginPath();
          ctx.moveTo(x, y + 8);
          ctx.lineTo(x - 5.5, y - 2);
          ctx.lineTo(x + 5.5, y - 2);
          ctx.closePath();
          ctx.fill();
          ctx.font = "bold 9px JetBrains Mono, monospace";
          ctx.fillText("SELL", x - 11, y - 6);
        }
      }
      const xIdx = dateIdx.get(sig.exit_date);
      if (xIdx !== undefined) {
        const x = xOf(xIdx);
        const y = yOf(sig.exit_price);
        ctx.strokeStyle = sig.net_pnl_pct >= 0 ? "#00d2ff" : "#ff9f1c";
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        ctx.moveTo(x - 4, y - 4);
        ctx.lineTo(x + 4, y + 4);
        ctx.moveTo(x + 4, y - 4);
        ctx.lineTo(x - 4, y + 4);
        ctx.stroke();
      }
    });
  }

  // Live Active Entry / Stop Loss / TP1 Levels
  if (tp && tp.decision !== "NO TRADE (WAIT)") {
    const drawLevel = (price, label, color) => {
      const y = yOf(price);
      if (y < pad.top || y > h - pad.bottom) return;
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.1;
      ctx.setLineDash([5, 4]);
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(w - pad.right, y);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = color;
      ctx.fillText(label, pad.left + 4, y - 3);
    };
    drawLevel(tp.entry_price, `ENTRY ${formatNum(tp.entry_price, tp.entry_price < 10 ? 4 : 2)}`, "#ff9f1c");
    drawLevel(tp.stop_loss, `SL ${formatNum(tp.stop_loss, tp.stop_loss < 10 ? 4 : 2)}`, "#ff4d6d");
    drawLevel(tp.take_profit_1, `TP1 ${formatNum(tp.take_profit_1, tp.take_profit_1 < 10 ? 4 : 2)}`, "#00e676");
  }

  // Bold UP / DOWN Forecast Arrow & Target Banner directly on Chart
  if (state.overlays.forecast) {
    const lastBar = series[series.length - 1];
    const lastX = xOf(series.length - 1);
    const lastY = yOf(lastBar.close);
    const projX = pad.left + plotW * 0.98;
    const targetY = yOf(pred.target_price);
    const isUp = pred.direction === "UP";
    const fcColor = isUp ? "#00e676" : "#ff4d6d";

    ctx.fillStyle = isUp ? "rgba(0,230,118,0.22)" : "rgba(255,77,109,0.22)";
    ctx.beginPath();
    ctx.moveTo(lastX, lastY);
    ctx.lineTo(projX, yOf(pred.target_high));
    ctx.lineTo(projX, yOf(pred.target_low));
    ctx.closePath();
    ctx.fill();

    ctx.strokeStyle = fcColor;
    ctx.lineWidth = 2.2;
    ctx.setLineDash([5, 3]);
    ctx.beginPath();
    ctx.moveTo(lastX, lastY);
    ctx.lineTo(projX, targetY);
    ctx.stroke();
    ctx.setLineDash([]);

    // Arrowhead at forecast target
    ctx.fillStyle = fcColor;
    ctx.beginPath();
    ctx.arc(projX, targetY, 4.5, 0, Math.PI * 2);
    ctx.fill();

    // Top-left & Top-right Chart Callout Badges
    const decLabel = tp ? tp.decision : (isUp ? "BUY BIAS" : "SELL BIAS");
    const badgeText = `${isUp ? "▲ WILL GO UP" : "▼ WILL GO DOWN"} (${formatSignedPct(pred.expected_move_pct)}) · ${pred.predicted_win_pct.toFixed(1)}% | ${decLabel}`;
    ctx.font = "bold 11px JetBrains Mono, monospace";
    const textW = ctx.measureText(badgeText).width + 16;
    const boxX = pad.left + 4;
    const boxY = pad.top + 2;
    ctx.fillStyle = "rgba(6, 9, 14, 0.88)";
    ctx.fillRect(boxX, boxY, textW, 20);
    ctx.strokeStyle = fcColor;
    ctx.lineWidth = 1.2;
    ctx.strokeRect(boxX, boxY, textW, 20);
    ctx.fillStyle = fcColor;
    ctx.fillText(badgeText, boxX + 8, boxY + 14);
  }

  // X axis date markers
  ctx.fillStyle = "#7a8da5";
  [0, Math.floor(series.length / 2), series.length - 1].forEach((idx) => {
    if (series[idx]) {
      ctx.fillText(series[idx].date, Math.max(pad.left, xOf(idx) - 32), h - 6);
    }
  });

  if (hoverIdx !== null && series[hoverIdx]) {
    const b = series[hoverIdx];
    const hx = xOf(hoverIdx);
    const hy = yOf(b.close);
    ctx.strokeStyle = "rgba(255,255,255,0.28)";
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(hx, pad.top);
    ctx.lineTo(hx, h - pad.bottom);
    ctx.moveTo(pad.left, hy);
    ctx.lineTo(w - pad.right, hy);
    ctx.stroke();
    ctx.setLineDash([]);
    el("price-chart-hover").textContent =
      `${b.date} | O:${formatNum(b.open)} H:${formatNum(b.high)} L:${formatNum(b.low)} C:${formatNum(b.close)}`;
  }
}

function drawEquityChart(hoverIdx = null) {
  if (!state.data || !state.data.equity_curve.length) return;
  const canvas = el("equity-canvas");
  const setup = setupHiDpiCanvas(canvas);
  if (!setup) return;
  const { ctx, w, h } = setup;
  const eq = state.data.equity_curve;

  const pad = { top: 14, right: 56, bottom: 24, left: 10 };
  const plotW = w - pad.left - pad.right;
  const plotH = h - pad.top - pad.bottom;

  let minV = 0;
  let maxV = 0;
  eq.forEach((pt) => {
    minV = Math.min(minV, pt.strategy_pct, pt.long_flat_pct, pt.buy_hold_pct);
    maxV = Math.max(maxV, pt.strategy_pct, pt.long_flat_pct, pt.buy_hold_pct);
  });
  const span = Math.max(5, maxV - minV);
  minV -= span * 0.08;
  maxV += span * 0.08;

  const xOf = (i) => pad.left + (i / Math.max(1, eq.length - 1)) * plotW;
  const yOf = (v) => pad.top + ((maxV - v) / (maxV - minV)) * plotH;

  ctx.clearRect(0, 0, w, h);

  ctx.strokeStyle = "#1a2534";
  ctx.lineWidth = 1;
  ctx.font = "10px JetBrains Mono, monospace";
  ctx.fillStyle = "#7a8da5";
  for (let g = 0; g <= 4; g += 1) {
    const val = minV + ((maxV - minV) * g) / 4;
    const y = yOf(val);
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(w - pad.right, y);
    ctx.stroke();
    ctx.fillText(`${val >= 0 ? "+" : ""}${val.toFixed(0)}%`, w - pad.right + 6, y + 3);
  }

  if (minV < 0 && maxV > 0) {
    ctx.strokeStyle = "#2d3c52";
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(pad.left, yOf(0));
    ctx.lineTo(w - pad.right, yOf(0));
    ctx.stroke();
    ctx.setLineDash([]);
  }

  const drawSeries = (key, color, width = 1.8) => {
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.beginPath();
    eq.forEach((pt, i) => {
      const x = xOf(i);
      const y = yOf(pt[key]);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
  };

  drawSeries("buy_hold_pct", "#6f8197", 1.5);
  drawSeries("long_flat_pct", "#00d2ff", 1.7);
  drawSeries("strategy_pct", "#ff9f1c", 2.1);

  ctx.fillStyle = "#7a8da5";
  [0, Math.floor(eq.length / 2), eq.length - 1].forEach((idx) => {
    if (eq[idx]) ctx.fillText(eq[idx].date, Math.max(pad.left, xOf(idx) - 32), h - 6);
  });

  if (hoverIdx !== null && eq[hoverIdx]) {
    const pt = eq[hoverIdx];
    const hx = xOf(hoverIdx);
    ctx.strokeStyle = "rgba(255,255,255,0.28)";
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(hx, pad.top);
    ctx.lineTo(hx, h - pad.bottom);
    ctx.stroke();
    ctx.setLineDash([]);
    el("eq-chart-hover").textContent =
      `${pt.date} | Net L/S: ${formatSignedPct(pt.strategy_pct, 1)} | L/Cash: ${formatSignedPct(pt.long_flat_pct, 1)} | B&H: ${formatSignedPct(pt.buy_hold_pct, 1)}`;
  }
}

function attachChartInteractions() {
  const handlePricePointer = (clientX, target) => {
    if (!state.data) return;
    const rect = target.getBoundingClientRect();
    const series = state.data.price_series.slice(-state.chartBars);
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left - 10) / ((rect.width - 78) * 0.93)));
    const idx = Math.min(series.length - 1, Math.floor(ratio * series.length));
    drawPriceChart(idx);
  };

  const priceCanvas = el("price-canvas");
  priceCanvas.addEventListener("mousemove", (e) => handlePricePointer(e.clientX, e.target));
  priceCanvas.addEventListener("touchmove", (e) => {
    if (e.touches[0]) handlePricePointer(e.touches[0].clientX, e.target);
  }, { passive: true });
  priceCanvas.addEventListener("mouseleave", () => drawPriceChart(null));

  const eqCanvas = el("equity-canvas");
  eqCanvas.addEventListener("mousemove", (e) => {
    if (!state.data) return;
    const rect = e.target.getBoundingClientRect();
    const eq = state.data.equity_curve;
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left - 10) / (rect.width - 66)));
    const idx = Math.min(eq.length - 1, Math.round(ratio * (eq.length - 1)));
    drawEquityChart(idx);
  });
  eqCanvas.addEventListener("mouseleave", () => drawEquityChart(null));

  window.addEventListener("resize", () => {
    drawPriceChart();
    drawEquityChart();
    drawEarthGlobe();
  });

  if (typeof window.ResizeObserver !== "undefined") {
    const ro = new ResizeObserver(() => {
      if (state.data) {
        drawPriceChart();
        drawEquityChart();
      }
      if (state.fnoData && state.fnoView === "workbench") {
        drawFnoPayoffChart(getSelectedFnoStrategy());
      }
      if (state.earthData) {
        drawEarthGlobe();
      }
    });
    const qWrap = el("quant-chart-wrap");
    const eqWrap = el("equity-canvas")?.parentElement;
    const fnoWrap = el("fno-payoff-canvas")?.parentElement;
    const earthWrap = el("earth-canvas")?.parentElement;
    if (qWrap) ro.observe(qWrap);
    if (eqWrap) ro.observe(eqWrap);
    if (fnoWrap) ro.observe(fnoWrap);
    if (earthWrap) ro.observe(earthWrap);
  }
}

function toggleAutoLive() {
  state.liveAuto = !state.liveAuto;
  state.chartCountdown = liveRefreshSeconds();
  updateLiveAutoBadges();
}

function tickLiveAuto() {
  if (!state.liveAuto || state.isScanning) return;
  state.chartCountdown -= 1;
  if (state.chartCountdown <= 0) {
    state.chartCountdown = liveRefreshSeconds();
    loadTickerStrip();
    if (["INDIA", "CRYPTO", "GLOBAL", "COMMODITIES", "FOREX"].includes(state.activeSection)) {
      selectInstrument(state.selectedTicker, state.selectedMarket, false, false, true);
    } else if (state.activeSection === "HOME") {
      loadGlobalEarth(state.earthCountry, false);
    }
  }
  updateLiveAutoBadges();
}

function initEvents() {
  el("live-auto-btn").addEventListener("click", toggleAutoLive);

  // Top section navigation
  el("site-nav").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-section]");
    if (!btn) return;
    switchSection(btn.dataset.section);
  });

  document.querySelectorAll("[data-jump-section]").forEach((btn) => {
    btn.addEventListener("click", () => switchSection(btn.dataset.jumpSection));
  });

  if (el("home-open-signals-btn")) {
    el("home-open-signals-btn").addEventListener("click", () => switchSection("SIGNALS"));
  }
  if (el("home-open-broker-btn")) {
    el("home-open-broker-btn").addEventListener("click", () => switchSection("BROKER"));
  }
  if (el("home-open-globe-btn")) {
    el("home-open-globe-btn").addEventListener("click", () => switchSection("NEWS"));
  }
  if (el("home-jump-crypto-btn")) {
    el("home-jump-crypto-btn").addEventListener("click", () => switchSection("CRYPTO"));
  }
  if (el("home-jump-india-btn")) {
    el("home-jump-india-btn").addEventListener("click", () => switchSection("INDIA"));
  }
  if (el("market-filter-signals-btn")) {
    el("market-filter-signals-btn").addEventListener("click", () => {
      const mkt = state.activeSection;
      if (["INDIA", "CRYPTO", "GLOBAL", "COMMODITIES", "FOREX"].includes(mkt)) {
        state.screenerMarket = mkt;
        el("screener-market-group").querySelectorAll("[data-screener-market]").forEach((b) => {
          b.classList.toggle("active", b.dataset.screenerMarket === mkt);
        });
      }
      switchSection("SIGNALS");
      runTradeScreener(false, false);
    });
  }
  if (el("market-to-broker-btn")) {
    el("market-to-broker-btn").addEventListener("click", () => switchSection("BROKER"));
  }

  el("market-tabs").addEventListener("click", (e) => {
    if (!e.target.matches(".tab-btn")) return;
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    e.target.classList.add("active");
    state.activeMarketTab = e.target.dataset.market;
    renderWatchlist();
  });

  el("watchlist-filter").addEventListener("input", (e) => {
    state.watchlistFilter = e.target.value;
    renderWatchlist();
  });

  document.querySelectorAll("[data-interval]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const iv = btn.dataset.interval;
      document.querySelectorAll("[data-interval]").forEach((b) => {
        b.classList.toggle("active", b.dataset.interval === iv);
      });
      state.interval = iv;
      if (el("home-stat-timeframe")) {
        el("home-stat-timeframe").textContent = `${state.interval.toUpperCase()} · ${state.period.toUpperCase()} Lookback`;
      }
      if (["INDIA", "CRYPTO", "GLOBAL", "COMMODITIES", "FOREX"].includes(state.activeSection) || state.data) {
        selectInstrument(state.selectedTicker, state.selectedMarket);
      }
      if (state.activeSection === "HOME" || state.activeSection === "SIGNALS") {
        runTradeScreener(false, false);
      }
    });
  });

  document.querySelectorAll("[data-horizon]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-horizon]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.horizon = Number(btn.dataset.horizon);
      if (["INDIA", "CRYPTO", "GLOBAL", "COMMODITIES", "FOREX"].includes(state.activeSection) || state.data) {
        selectInstrument(state.selectedTicker, state.selectedMarket);
      }
      if (state.activeSection === "HOME" || state.activeSection === "SIGNALS") {
        runTradeScreener(false, false);
      }
    });
  });

  document.querySelectorAll("[data-bars]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-bars]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.chartBars = Number(btn.dataset.bars);
      drawPriceChart();
    });
  });

  el("overlay-toggles").addEventListener("click", (e) => {
    if (!e.target.matches("[data-overlay]")) return;
    const key = e.target.dataset.overlay;
    state.overlays[key] = !state.overlays[key];
    e.target.classList.toggle("active", state.overlays[key]);
    drawPriceChart();
  });

  el("apply-risk-btn").addEventListener("click", () => {
    const cap = Number(el("capital-input").value);
    const rsk = Number(el("risk-pct-input").value);
    const slip = Number(el("slippage-input").value);
    if (cap > 0) {
      state.capital = cap;
      state.calcAmount = cap;
      el("calc-amount-input").value = cap;
    }
    if (rsk >= 0.25 && rsk <= 5.0) {
      state.riskPct = rsk;
      state.calcRiskPct = rsk;
      el("calc-risk-input").value = rsk;
    }
    if (slip >= 0) state.slippageBps = slip;
    updateCalcFormulaHint();
    renderTradeScreener();
    selectInstrument(state.selectedTicker, state.selectedMarket);
  });

  const syncStrategy = (newStrat) => {
    state.strategy = newStrat;
    el("strategy-select").value = newStrat;
    if (el("screener-strategy-select")) el("screener-strategy-select").value = newStrat;
    if (el("home-stat-strategy")) el("home-stat-strategy").textContent = newStrat;
    if (state.data) {
      selectInstrument(state.selectedTicker, state.selectedMarket);
    }
    runTradeScreener(false, false);
  };

  el("strategy-select").addEventListener("change", (e) => syncStrategy(e.target.value));
  if (el("screener-strategy-select")) {
    el("screener-strategy-select").addEventListener("change", (e) => syncStrategy(e.target.value));
  }

  document.querySelectorAll("[data-period]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-period]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.period = btn.dataset.period;
      if (el("home-stat-timeframe")) {
        el("home-stat-timeframe").textContent = `${state.interval.toUpperCase()} · ${state.period.toUpperCase()} Lookback`;
      }
      if (["INDIA", "CRYPTO", "GLOBAL", "COMMODITIES", "FOREX"].includes(state.activeSection) || state.data) {
        selectInstrument(state.selectedTicker, state.selectedMarket);
      }
      if (state.activeSection === "HOME" || state.activeSection === "SIGNALS") {
        runTradeScreener(false, false);
      }
    });
  });

  // Screener filters & Amount / Risk P&L Calculator controls
  el("screener-market-group").addEventListener("click", (e) => {
    if (!e.target.matches("[data-screener-market]")) return;
    el("screener-market-group").querySelectorAll("[data-screener-market]").forEach((b) => b.classList.remove("active"));
    e.target.classList.add("active");
    state.screenerMarket = e.target.dataset.screenerMarket;
    runTradeScreener(false, false);
  });

  el("screener-filter-select").addEventListener("change", (e) => {
    state.screenerFilter = e.target.value;
    renderTradeScreener();
  });

  el("screener-sort-select").addEventListener("change", (e) => {
    state.screenerSort = e.target.value;
    renderTradeScreener();
  });

  el("screener-scan-btn").addEventListener("click", () => runTradeScreener(true, false));
  el("screener-deep-btn").addEventListener("click", () => runTradeScreener(true, true));

  el("calc-mode-group").addEventListener("click", (e) => {
    if (!e.target.matches("[data-calc-mode]")) return;
    el("calc-mode-group").querySelectorAll("[data-calc-mode]").forEach((b) => b.classList.remove("active"));
    e.target.classList.add("active");
    state.calcMode = e.target.dataset.calcMode;
    updateCalcFormulaHint();
    renderTradeScreener();
    if (state.data && state.data.trade_plan) {
      const px = currencyPrefix(state.data.market, state.data.ticker);
      const dec = state.data.last_close < 10 ? 4 : 2;
      renderTradePlan(state.data.trade_plan, px, dec, state.data.slippage_bps, state.data.market, state.data.ticker);
    }
  });

  const applyCalcInputs = () => {
    const amt = Number(el("calc-amount-input").value);
    const rsk = Number(el("calc-risk-input").value);
    if (amt > 0) {
      state.calcAmount = amt;
      state.capital = amt;
      el("capital-input").value = amt;
      el("calc-quick-chips").querySelectorAll("[data-calc-amt]").forEach((b) => {
        b.classList.toggle("active", Number(b.dataset.calcAmt) === amt);
      });
    }
    if (rsk >= 0.25 && rsk <= 5.0) {
      state.calcRiskPct = rsk;
      state.riskPct = rsk;
      el("risk-pct-input").value = rsk;
    }
    updateCalcFormulaHint();
    renderTradeScreener();
    if (state.data && state.data.trade_plan) {
      const px = currencyPrefix(state.data.market, state.data.ticker);
      const dec = state.data.last_close < 10 ? 4 : 2;
      renderTradePlan(state.data.trade_plan, px, dec, state.data.slippage_bps, state.data.market, state.data.ticker);
    }
  };

  el("calc-amount-input").addEventListener("input", applyCalcInputs);
  el("calc-risk-input").addEventListener("input", applyCalcInputs);
  el("calc-quick-chips").addEventListener("click", (e) => {
    if (!e.target.matches("[data-calc-amt]")) return;
    const val = Number(e.target.dataset.calcAmt);
    el("calc-amount-input").value = val;
    applyCalcInputs();
  });

  // F&O Strategy Panel & Dedicated F&O Desk Controls
  if (el("fno-view-tabs")) {
    el("fno-view-tabs").addEventListener("click", (e) => {
      if (!e.target.matches("[data-fno-view]")) return;
      state.fnoView = e.target.dataset.fnoView;
      el("fno-view-tabs").querySelectorAll("[data-fno-view]").forEach((b) => {
        b.classList.toggle("active", b.dataset.fnoView === state.fnoView);
      });
      if (el("fno-workbench-grid")) el("fno-workbench-grid").classList.toggle("hidden", state.fnoView !== "workbench");
      if (el("fno-chain-view")) el("fno-chain-view").classList.toggle("hidden", state.fnoView !== "chain");
      if (state.fnoView === "workbench" && state.fnoData) {
        requestAnimationFrame(() => drawFnoPayoffChart(getSelectedFnoStrategy()));
      }
    });
  }

  if (el("fno-expiry-group")) {
    el("fno-expiry-group").addEventListener("click", (e) => {
      if (!e.target.matches("[data-fno-exp]")) return;
      el("fno-expiry-group").querySelectorAll("[data-fno-exp]").forEach((b) => b.classList.remove("active"));
      e.target.classList.add("active");
      state.fnoExpiryDays = Number(e.target.dataset.fnoExp);
      const tk = state.activeSection === "FNO" ? state.fnoDeskTicker : state.selectedTicker;
      const mkt = state.activeSection === "FNO" ? state.fnoDeskMarket : state.selectedMarket;
      loadFnoStrategies(tk, mkt, false);
    });
  }

  const updateFnoLots = (val) => {
    const clamped = Math.max(1, Math.min(50, Math.round(Number(val) || 1)));
    state.fnoLots = clamped;
    if (el("fno-lots-input")) el("fno-lots-input").value = clamped;
    const tk = state.activeSection === "FNO" ? state.fnoDeskTicker : state.selectedTicker;
    const mkt = state.activeSection === "FNO" ? state.fnoDeskMarket : state.selectedMarket;
    loadFnoStrategies(tk, mkt, false);
  };
  if (el("fno-lot-minus")) el("fno-lot-minus").addEventListener("click", () => updateFnoLots(state.fnoLots - 1));
  if (el("fno-lot-plus")) el("fno-lot-plus").addEventListener("click", () => updateFnoLots(state.fnoLots + 1));
  if (el("fno-lots-input")) el("fno-lots-input").addEventListener("change", (e) => updateFnoLots(e.target.value));
  if (el("fno-refresh-btn")) {
    el("fno-refresh-btn").addEventListener("click", () => {
      const tk = state.activeSection === "FNO" ? state.fnoDeskTicker : state.selectedTicker;
      const mkt = state.activeSection === "FNO" ? state.fnoDeskMarket : state.selectedMarket;
      loadFnoStrategies(tk, mkt, true);
    });
  }

  if (el("fno-broker-group")) {
    el("fno-broker-group").addEventListener("click", (e) => {
      if (!e.target.matches("[data-fno-broker]")) return;
      el("fno-broker-group").querySelectorAll("[data-fno-broker]").forEach((b) => b.classList.remove("active"));
      e.target.classList.add("active");
      state.fnoBroker = e.target.dataset.fnoBroker;
      const isLive = state.fnoBroker !== "PAPER";
      if (el("fno-arm-wrap")) el("fno-arm-wrap").classList.toggle("hidden", !isLive);
      if (el("fno-execute-btn")) {
        el("fno-execute-btn").textContent = isLive ? "🚀 EXECUTE LIVE NFO ORDER" : "⚡ PAPER TRADE F&O STRATEGY";
      }
    });
  }

  if (el("fno-execute-btn")) {
    el("fno-execute-btn").addEventListener("click", () => executeFnoStrategy(null));
  }

  document.querySelectorAll("[data-fno-tk]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-fno-tk]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.fnoDeskTicker = btn.dataset.fnoTk;
      state.fnoDeskMarket = btn.dataset.fnoMkt;
      loadFnoStrategies(state.fnoDeskTicker, state.fnoDeskMarket, false);
    });
  });

  const payoffCanvas = el("fno-payoff-canvas");
  if (payoffCanvas) {
    const onMove = (clientX, target) => {
      const strat = getSelectedFnoStrategy();
      if (!strat || !strat.payoff_curve || !strat.payoff_curve.length) return;
      const rect = target.getBoundingClientRect();
      const ratio = Math.max(0, Math.min(1, (clientX - rect.left - 14) / Math.max(1, rect.width - 82)));
      const idx = Math.min(strat.payoff_curve.length - 1, Math.round(ratio * (strat.payoff_curve.length - 1)));
      drawFnoPayoffChart(strat, idx);
    };
    payoffCanvas.addEventListener("mousemove", (e) => onMove(e.clientX, e.target));
    payoffCanvas.addEventListener("touchmove", (e) => {
      if (e.touches[0]) onMove(e.touches[0].clientX, e.target);
    }, { passive: true });
    payoffCanvas.addEventListener("mouseleave", () => drawFnoPayoffChart(getSelectedFnoStrategy(), null));
  }

  el("chart-source-group").addEventListener("click", (e) => {
    if (!e.target.matches("[data-chart-src]")) return;
    el("chart-source-group").querySelectorAll("[data-chart-src]").forEach((b) => b.classList.remove("active"));
    e.target.classList.add("active");
    state.chartSource = e.target.dataset.chartSrc;
    renderActiveChartView();
  });

  el("broker-select-group").addEventListener("click", (e) => {
    if (!e.target.matches("[data-broker]")) return;
    el("broker-select-group").querySelectorAll("[data-broker]").forEach((b) => b.classList.remove("active"));
    e.target.classList.add("active");
    state.broker = e.target.dataset.broker;
    if (state.data) syncExecTicketFromAnalysis(state.data);
  });

  el("toggle-creds-btn").addEventListener("click", () => {
    el("creds-drawer").classList.toggle("hidden");
  });

  el("save-creds-btn").addEventListener("click", saveBrokerCreds);
  el("test-cdx-btn").addEventListener("click", testCoinDcxBalance);
  el("auth-lock-btn").addEventListener("click", () => el("auth-modal").classList.remove("hidden"));
  el("auth-modal-close").addEventListener("click", () => el("auth-modal").classList.add("hidden"));
  el("auth-submit-btn").addEventListener("click", submitAuthLogin);
  el("auth-password-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") submitAuthLogin();
  });
  el("load-nfo-btn").addEventListener("click", loadZerodhaNfoContracts);
  el("execute-order-btn").addEventListener("click", submitQuantOrder);
  el("quick-paper-btn").addEventListener("click", quickPaperSuggestion);
  el("refresh-paper-btn").addEventListener("click", () => loadPaperPortfolio(true));
  el("reset-paper-btn").addEventListener("click", resetPaperAccount);
  el("fullscreen-chart-btn").addEventListener("click", toggleChartFullscreen);

  el("earth-spin-btn").addEventListener("click", () => {
    state.earthSpin = !state.earthSpin;
    el("earth-spin-btn").textContent = state.earthSpin ? "⟳ AUTO-SPIN: ON" : "⟳ AUTO-SPIN: OFF";
  });
  el("earth-refresh-btn").addEventListener("click", () => loadGlobalEarth(state.earthCountry, true));
  el("earth-load-index-btn").addEventListener("click", () => {
    if (state.earthData && state.earthData.selected_country) {
      const c = state.earthData.selected_country;
      selectInstrument(c.index_ticker, null, false, true);
    }
  });
  el("photo-modal-close").addEventListener("click", () => el("photo-modal").classList.add("hidden"));
  el("photo-modal").addEventListener("click", (e) => {
    if (e.target === el("photo-modal")) el("photo-modal").classList.add("hidden");
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      el("photo-modal").classList.add("hidden");
      if (state.chartFullscreen) toggleChartFullscreen();
    }
  });

  el("news-sector-tabs").addEventListener("click", (e) => {
    if (!e.target.matches("[data-news-sector]")) return;
    el("news-sector-tabs").querySelectorAll("[data-news-sector]").forEach((b) => b.classList.remove("active"));
    e.target.classList.add("active");
    state.newsSector = e.target.dataset.newsSector;
    loadSectorNews(false);
  });

  el("ticker-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const val = el("ticker-input").value.trim().toUpperCase();
    if (!val) return;
    selectInstrument(val, null, false, true);
    el("ticker-input").value = "";
  });

  el("refresh-btn").addEventListener("click", () => {
    loadTickerStrip();
    if (state.activeSection === "HOME" || state.activeSection === "SIGNALS") {
      runTradeScreener(true, false);
    } else if (state.activeSection === "NEWS") {
      loadSectorNews(true);
      loadGlobalEarth(state.earthCountry, true);
    } else if (state.activeSection === "BROKER") {
      loadPaperPortfolio(true);
      loadExecutions();
    } else {
      selectInstrument(state.selectedTicker, state.selectedMarket, true);
    }
  });

  el("toggle-scanner-btn").addEventListener("click", () => {
    switchSection("SIGNALS");
  });
}

async function runTradeScreener(refresh = false, full = false) {
  if (state.isScanning && !refresh && !full) return;
  if (state.scanController) {
    state.scanController.abort();
  }
  const controller = new AbortController();
  state.scanController = controller;
  state.isScanning = true;
  const t0 = performance.now();

  const btn = el("screener-scan-btn");
  const deepBtn = el("screener-deep-btn");
  const grid = el("screener-cards-grid");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "SCANNING...";
  }
  if (deepBtn) deepBtn.disabled = true;
  el("screener-meta").textContent = `Scanning ${state.screenerMarket} · ${state.strategy} (${state.interval.toUpperCase()} / ${state.period.toUpperCase()})...`;
  grid.innerHTML = `<div class="scanner-empty">Scanning ${escapeHtml(state.screenerMarket)} instruments with purged walk-forward &amp; ${escapeHtml(state.strategy)}...</div>`;

  try {
    const params = new URLSearchParams({
      market: state.screenerMarket,
      strategy: state.strategy,
      horizon: String(state.horizon),
      interval: state.interval,
      period: state.period,
      slippage_bps: String(state.slippageBps),
      full: full ? "true" : "false",
      refresh: refresh ? "true" : "false",
    });
    const resp = await fetch(`/api/scan?${params.toString()}`, { signal: controller.signal });
    const payload = await resp.json();
    if (!resp.ok) {
      throw new Error(payload.detail || "Scan failed");
    }
    const dur = payload.scan_duration_sec ?? ((performance.now() - t0) / 1000).toFixed(1);
    state.scanResults = payload;
    el("screener-meta").textContent =
      `${payload.total_scanned} scanned in ${dur}s · ${payload.strategy} · ${payload.interval.toUpperCase()} · ${payload.scanned_at}`;
    if (el("sum-scanned")) el("sum-scanned").textContent = String(payload.total_scanned ?? payload.count);
    if (el("sum-working")) el("sum-working").textContent = String(payload.strategy_working_count ?? 0);
    if (el("sum-actionable")) el("sum-actionable").textContent = String(payload.actionable_count ?? 0);
    if (el("sum-ready")) el("sum-ready").textContent = String(payload.trade_ready_count ?? 0);
    if (el("home-stat-ready")) el("home-stat-ready").textContent = String(payload.trade_ready_count ?? 0);
    if (el("home-stat-working")) {
      el("home-stat-working").textContent = `${payload.strategy_working_count ?? 0} / ${payload.total_scanned ?? payload.count}`;
    }
    renderTradeScreener();
  } catch (err) {
    if (err.name === "AbortError") return;
    grid.innerHTML = `<div class="scanner-empty down-text">Scan error: ${escapeHtml(err.message)}</div>`;
  } finally {
    if (state.scanController === controller) {
      state.isScanning = false;
      state.scanController = null;
      if (btn) {
        btn.disabled = false;
        btn.textContent = "⚡ SCAN NOW";
      }
      if (deepBtn) deepBtn.disabled = false;
    }
  }
}

async function paperTradeSignalCard(row, pm) {
  if (!pm || pm.qty <= 0) {
    setBanner("Cannot execute paper trade: calculated Qty is 0 (increase Amount).", true);
    return;
  }
  const side = row.side === "SHORT" ? "SELL" : "BUY";
  const body = {
    broker: "PAPER",
    ticker: row.ticker,
    side,
    quantity: Math.max(0.0001, pm.qty),
    strategy: row.strategy || state.strategy,
    entry_price: row.entry_price,
    stop_loss: row.stop_loss,
    take_profit: row.take_profit_1,
    risk_pct: state.calcRiskPct || state.riskPct,
    tradingsymbol: row.ticker,
    exchange: row.market === "INDIA" ? "NSE" : row.market,
    product: row.market === "CRYPTO" ? "SPOT" : "MIS",
    order_type: "MARKET",
    confirm_live: false,
  };
  try {
    const resp = await fetch("/api/execute", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (resp.status === 401) {
      el("auth-modal").classList.remove("hidden");
      throw new Error("Terminal locked — unlock with APP_PASSWORD first.");
    }
    const res = await resp.json();
    if (!resp.ok) throw new Error(res.detail || "Paper trade failed");
    const px = currencyPrefix(row.market, row.ticker);
    setBanner(
      `Paper Trade Opened: ${res.ticket.side} ${res.ticket.quantity} ${res.ticket.symbol} @ ${px}${res.ticket.entry_price} (SL ${px}${res.ticket.stop_loss} | TP1 ${px}${res.ticket.take_profit})`,
    );
    showToast(
      `Paper ${res.ticket.side} Opened`,
      `${res.ticket.quantity} ${res.ticket.symbol} @ ${px}${res.ticket.entry_price} (SL ${px}${res.ticket.stop_loss} · TP ${px}${res.ticket.take_profit})`,
      "success",
      "View Portfolio →",
      () => switchSection("BROKER"),
    );
    await loadExecutions();
    await loadPaperPortfolio(false);
  } catch (err) {
    setBanner(`Paper trade error: ${err.message}`, true);
    showToast("Paper Trade Failed", err.message, "error");
  }
}

function renderTradeScreener() {
  const grid = el("screener-cards-grid");
  const payload = state.scanResults;
  if (!grid || !payload || !payload.items) return;

  let rows = [...payload.items];
  const f = state.screenerFilter;
  if (f === "TRADE_READY") {
    rows = rows.filter((r) => !r.trade_decision.startsWith("NO TRADE") && r.strategy_successful);
  } else if (f === "ACTIONABLE") {
    rows = rows.filter((r) => !r.trade_decision.startsWith("NO TRADE"));
  } else if (f === "BUY") {
    rows = rows.filter((r) => r.trade_decision === "TAKE BUY");
  } else if (f === "SHORT") {
    rows = rows.filter((r) => r.trade_decision === "TAKE SELL SHORT");
  }

  rows.sort((a, b) => {
    if (state.screenerSort === "pf") return (b.profit_factor || 0) - (a.profit_factor || 0);
    if (state.screenerSort === "ret") return (b.net_oos_ret_pct || 0) - (a.net_oos_ret_pct || 0);
    if (state.screenerSort === "rr") return (b.risk_reward_1 || 0) - (a.risk_reward_1 || 0);
    if (state.screenerSort === "conf") return (b.predicted_win_pct || 0) - (a.predicted_win_pct || 0);
    const aReady = (!a.trade_decision.startsWith("NO TRADE") && a.strategy_successful) ? 1 : 0;
    const bReady = (!b.trade_decision.startsWith("NO TRADE") && b.strategy_successful) ? 1 : 0;
    if (bReady !== aReady) return bReady - aReady;
    const aAct = a.trade_decision.startsWith("NO TRADE") ? 0 : 1;
    const bAct = b.trade_decision.startsWith("NO TRADE") ? 0 : 1;
    if (bAct !== aAct) return bAct - aAct;
    const aWork = a.strategy_successful ? 1 : 0;
    const bWork = b.strategy_successful ? 1 : 0;
    if (bWork !== aWork) return bWork - aWork;
    return (b.profit_factor || 0) - (a.profit_factor || 0);
  });

  if (!rows.length) {
    const total = payload.items.length;
    grid.innerHTML = `
      <div class="screener-empty-box">
        <div>
          <strong>No assets match "${escapeHtml(f)}" in ${escapeHtml(state.screenerMarket)} right now</strong>
          <p class="panel-meta">Scanned ${total} instruments: ${payload.strategy_working_count || 0} passed strategy expectancy (PF ≥ 1.02) and ${payload.actionable_count || 0} triggered active live signals.</p>
        </div>
        <div class="screener-empty-actions">
          <button class="cmd-btn" id="empty-show-working-btn">SHOW ACTIONABLE ONLY</button>
          <button class="action-btn" id="empty-show-all-btn">SHOW ALL ${total} SCANNED</button>
        </div>
      </div>
    `;
    const b1 = el("empty-show-working-btn");
    const b2 = el("empty-show-all-btn");
    if (b1) b1.addEventListener("click", () => { state.screenerFilter = "ACTIONABLE"; el("screener-filter-select").value = "ACTIONABLE"; renderTradeScreener(); });
    if (b2) b2.addEventListener("click", () => { state.screenerFilter = "ALL"; el("screener-filter-select").value = "ALL"; renderTradeScreener(); });
    return;
  }

  grid.innerHTML = "";
  rows.forEach((r) => {
    const px = currencyPrefix(r.market, r.ticker);
    const dec = r.last_close < 10 ? 4 : 2;
    const isBuy = r.trade_decision === "TAKE BUY" || r.side === "BUY";
    const isActionable = !r.trade_decision.startsWith("NO TRADE");
    const decCls = r.trade_decision === "TAKE BUY" ? "buy" : r.trade_decision === "TAKE SELL SHORT" ? "short" : "wait";
    const mktLabel = r.market === "METALS" ? "COMMODITIES" : r.market;
    const chgCls = r.daily_change_pct >= 0 ? "up-text" : "down-text";
    const tpSign = isBuy ? "+" : "-";

    const pm = computePositionMetrics(
      r.entry_price,
      r.stop_loss,
      r.take_profit_1,
      r.take_profit_2 || r.take_profit_1,
      r.market,
      r.ticker,
      state.calcMode,
      state.calcAmount,
      state.calcRiskPct
    );
    const qtyDec = pm.qty >= 10 ? 2 : 4;
    const qtyStr = formatNum(pm.qty, pm.qty % 1 === 0 ? 0 : qtyDec);

    const proofBadge = r.strategy_successful
      ? `<span class="proof-badge good">✓ STRATEGY WORKING · PF ${(r.profit_factor || 0).toFixed(2)} · Net ${formatSignedPct(r.net_oos_ret_pct, 1)}</span>`
      : `<span class="proof-badge weak">⚠ STRATEGY WEAK · PF ${(r.profit_factor || 0).toFixed(2)} · Net ${formatSignedPct(r.net_oos_ret_pct, 1)}</span>`;

    const spotNote = (r.market === "CRYPTO" && r.trade_decision === "TAKE SELL SHORT")
      ? `<div class="spot-note">Note: CoinDCX Spot is Long-Only (short applies to Futures; Spot L/Cash ${formatSignedPct(r.long_flat_ret_pct, 1)}).</div>`
      : "";

    const reasonsHtml = (r.reasons || []).map((chk) => {
      const cls = chk.status === "PASS" ? "pass" : chk.status === "FAIL" ? "fail" : "warn";
      return `<span class="mini-rule ${cls}" title="${escapeHtml(chk.detail)}">${chk.status === "PASS" ? "✓" : chk.status === "FAIL" ? "✕" : "!"} ${escapeHtml(chk.rule)}</span>`;
    }).join("");

    const card = document.createElement("article");
    card.className = `signal-card ${isActionable && r.strategy_successful ? "trade-ready-card" : ""}`;
    card.innerHTML = `
      <div class="signal-card-head">
        <div>
          <span class="market-badge">${escapeHtml(mktLabel)}</span>
          <strong class="signal-sym">${escapeHtml(r.ticker)}</strong>
          <span class="signal-name">${escapeHtml(r.name)}</span>
        </div>
        <div class="signal-price-col">
          <strong>${px}${formatNum(r.last_close, dec)}</strong>
          <span class="${chgCls}">${formatSignedPct(r.daily_change_pct)}</span>
        </div>
      </div>

      <div class="signal-badges-row">
        <span class="decision-badge ${decCls}">${escapeHtml(r.trade_decision)} (${escapeHtml(r.trade_score)})</span>
        ${proofBadge}
      </div>

      <div class="signal-levels-grid">
        <div><span>ENTRY</span><strong>${px}${formatNum(r.entry_price, dec)}</strong></div>
        <div><span class="down-text">STOP LOSS</span><strong class="down-text">${px}${formatNum(r.stop_loss, dec)} (-${Number(r.stop_distance_pct || 0).toFixed(2)}%)</strong></div>
        <div><span class="up-text">TARGET 1 (${r.risk_reward_1}R)</span><strong class="up-text">${px}${formatNum(r.take_profit_1, dec)} (${tpSign}${Number(r.target_1_pct || 0).toFixed(2)}%)</strong></div>
        <div><span class="up-text">TARGET 2 (${r.risk_reward_2 || r.risk_reward_1}R)</span><strong class="up-text">${px}${formatNum(r.take_profit_2 || r.take_profit_1, dec)} (${tpSign}${Number(r.target_2_pct || r.target_1_pct || 0).toFixed(2)}%)</strong></div>
      </div>

      <div class="signal-pnl-box">
        <div class="pnl-cell">
          <span>QTY (${state.calcMode === "RISK" ? `RISK ${state.calcRiskPct}%` : "BY AMOUNT"})</span>
          <strong class="cyan">${qtyStr} units</strong>
          <small>${px}${formatNum(pm.capitalUsed, 0)} used</small>
        </div>
        <div class="pnl-cell">
          <span class="down-text">MAX LOSS AT SL</span>
          <strong class="down-text">-${px}${formatNum(pm.slLossAmt, 2)}</strong>
          <small>-${pm.slLossPct.toFixed(2)}% price (${pm.slCapPct.toFixed(2)}% cap)</small>
        </div>
        <div class="pnl-cell">
          <span class="up-text">PROFIT AT TP1</span>
          <strong class="up-text">+${px}${formatNum(pm.tp1ProfitAmt, 2)}</strong>
          <small>+${pm.tp1ProfitPct.toFixed(2)}% price (+${pm.tp1CapPct.toFixed(2)}% cap)</small>
        </div>
        <div class="pnl-cell">
          <span class="up-text">PROFIT AT TP2</span>
          <strong class="up-text">+${px}${formatNum(pm.tp2ProfitAmt, 2)}</strong>
          <small>+${pm.tp2ProfitPct.toFixed(2)}% price (+${pm.tp2CapPct.toFixed(2)}% cap)</small>
        </div>
      </div>

      <div class="signal-clarification">
        <div class="clarification-headline">${escapeHtml(r.headline || r.combined_stance)}</div>
        ${spotNote}
        <div class="signal-reasons-pills">${reasonsHtml}</div>
        <div class="signal-stats-line">
          <span>OOS Spot L/Cash: <strong class="${r.long_flat_ret_pct >= 0 ? "up-text" : "down-text"}">${formatSignedPct(r.long_flat_ret_pct, 1)}</strong></span>
          <span>Sharpe: <strong>${Number(r.sharpe_ratio || 0).toFixed(2)}</strong></span>
          <span>DD: <strong>${Number(r.max_drawdown_pct || 0).toFixed(1)}%</strong></span>
          <span>Trades: <strong>${r.strategy_trades || 0} (${r.strategy_win_pct != null ? `${r.strategy_win_pct}%` : "--"} win)</strong></span>
        </div>
      </div>

      <div class="signal-card-actions">
        <button class="action-btn card-chart-btn">📊 CHART &amp; FULL ANALYSIS</button>
        <button class="cmd-btn card-paper-btn">⚡ PAPER TRADE (${qtyStr} QTY)</button>
      </div>
    `;

    card.querySelector(".card-chart-btn").addEventListener("click", () => {
      selectInstrument(r.ticker, r.market, false, true);
    });
    card.querySelector(".card-paper-btn").addEventListener("click", () => {
      paperTradeSignalCard(r, pm);
    });
    grid.appendChild(card);
  });
}

async function loadSectorNews(refresh = false) {
  try {
    const params = new URLSearchParams({
      sector: state.newsSector,
      refresh: refresh ? "true" : "false",
    });
    const resp = await fetch(`/api/news?${params.toString()}`);
    const json = await resp.json();
    if (!resp.ok) throw new Error(json.detail || "News error");
    state.sectorNews = json;
    renderSectorNews(json);
  } catch (err) {
    el("sector-news-grid").innerHTML = `<div class="scanner-empty down-text">Live news unavailable: ${escapeHtml(err.message)}</div>`;
  }
}

function renderSectorNews(data) {
  const strip = el("sector-pulse-strip");
  const summary = data.sector_summary || {};
  strip.innerHTML = Object.entries(summary).map(([sec, info]) => {
    const cls = info.condition === "BULLISH" ? "up-text" : info.condition === "BEARISH" ? "down-text" : "amber";
    return `
      <button class="sector-pulse-chip" data-pulse-sec="${escapeHtml(sec)}">
        <span>${escapeHtml(sec)}</span>
        <strong class="${cls}">${escapeHtml(info.condition)} (${info.score_pct >= 0 ? "+" : ""}${info.score_pct})</strong>
      </button>
    `;
  }).join("");

  strip.querySelectorAll("[data-pulse-sec]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.newsSector = btn.dataset.pulseSec;
      el("news-sector-tabs").querySelectorAll("[data-news-sector]").forEach((b) => {
        b.classList.toggle("active", b.dataset.newsSector === state.newsSector);
      });
      loadSectorNews(false);
    });
  });

  renderHomeSectorMood(data);

  const grid = el("sector-news-grid");
  const articles = data.articles || [];
  if (!articles.length) {
    grid.innerHTML = `<div class="scanner-empty">No recent headlines in this sector right now.</div>`;
    return;
  }

  grid.innerHTML = articles.map((a) => {
    const tagCls = a.sentiment_label === "BULLISH" ? "cond-bullish" : a.sentiment_label === "BEARISH" ? "cond-bearish" : "cond-neutral";
    const safeUrl = safeHttpUrl(a.url);
    const titleHtml = safeUrl
      ? `<a class="news-title" href="${safeUrl}" target="_blank" rel="noopener noreferrer">${escapeHtml(a.title)}</a>`
      : `<span class="news-title">${escapeHtml(a.title)}</span>`;
    return `
      <article class="sector-card">
        <div class="news-item-top">
          <span class="sector-tag">${escapeHtml(a.sector)}</span>
          <span class="sent-tag ${tagCls}">${escapeHtml(a.sentiment_label)} (${a.sentiment_score >= 0 ? "+" : ""}${a.sentiment_score})</span>
        </div>
        ${titleHtml}
        <span class="news-meta">${escapeHtml(a.publisher)} · ${escapeHtml(a.published_at)}</span>
        ${a.summary ? `<p class="news-snippet">${escapeHtml(a.summary)}</p>` : ""}
      </article>
    `;
  }).join("");
}

function tickLiveNews() {
  state.newsCountdown -= 1;
  if (state.newsCountdown <= 0) {
    state.newsCountdown = state.activeSection === "NEWS" ? 15 : 45;
    loadSectorNews(false);
  }
  const stamp = state.sectorNews ? state.sectorNews.updated_at : "syncing...";
  el("sector-news-timer").textContent = `LIVE FEED · UPDATED ${stamp} · REFRESH IN ${state.newsCountdown}s`;
}

async function loadBrokerStatus() {
  try {
    const resp = await fetch("/api/brokers/status");
    const st = await resp.json();
    state.brokerStatus = st;
    const cdxStr = st.coindcx.connected ? "CoinDCX: LIVE" : "CoinDCX: Needs Key";
    const zdStr = st.zerodha.connected ? "Zerodha: LIVE" : "Zerodha: Needs Login";
    el("broker-status-line").textContent = `Paper Sim: READY · ${cdxStr} · ${zdStr}`;
    const loginLink = el("kite-login-link");
    if (st.zerodha.login_url) {
      loginLink.href = st.zerodha.login_url;
      loginLink.classList.remove("hidden");
    } else {
      loginLink.classList.add("hidden");
    }
  } catch {
    el("broker-status-line").textContent = "Broker status check failed";
  }
}

async function checkAuthStatus() {
  try {
    const resp = await fetch("/api/auth/status");
    const st = await resp.json();
    const lockBtn = el("auth-lock-btn");
    if (st.password_required) {
      lockBtn.classList.remove("hidden");
      lockBtn.textContent = st.authenticated ? "🔓 UNLOCKED" : "🔒 UNLOCK";
      if (!st.authenticated) {
        el("auth-feedback").textContent = "Locked — enter APP_PASSWORD to access broker/paper routes.";
      }
    } else {
      lockBtn.classList.add("hidden");
    }
  } catch {
    // ignore
  }
}

async function submitAuthLogin() {
  const pw = el("auth-password-input").value;
  el("auth-feedback").textContent = "Verifying...";
  try {
    const resp = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: pw }),
    });
    const res = await resp.json();
    if (!resp.ok) throw new Error(res.detail || "Invalid password");
    el("auth-password-input").value = "";
    el("auth-modal").classList.add("hidden");
    await checkAuthStatus();
    await loadPaperPortfolio(false);
    await loadExecutions();
    setBanner("Terminal unlocked for this session.");
  } catch (err) {
    el("auth-feedback").textContent = err.message;
  }
}

async function testCoinDcxBalance() {
  const line = el("cdx-balance-line");
  line.textContent = "Checking CoinDCX wallet balances...";
  try {
    const resp = await fetch("/api/brokers/coindcx/balances");
    if (resp.status === 401) {
      el("auth-modal").classList.remove("hidden");
      throw new Error("Terminal locked — unlock with APP_PASSWORD first.");
    }
    const res = await resp.json();
    if (!resp.ok) throw new Error(res.detail || "Failed to fetch CoinDCX balances");
    if (!res.balances.length) {
      line.textContent = "CoinDCX connected! (0 non-zero balances found).";
    } else {
      const summary = res.balances.slice(0, 6).map((b) => `${b.currency}: ${b.balance}`).join(" · ");
      line.innerHTML = `<span class="up-text">CoinDCX Connected:</span> ${escapeHtml(summary)}`;
    }
  } catch (err) {
    line.innerHTML = `<span class="down-text">${escapeHtml(err.message)}</span>`;
  }
}

async function saveBrokerCreds() {
  const payload = {
    coindcx_api_key: el("cdx-key-input").value || null,
    coindcx_api_secret: el("cdx-secret-input").value || null,
    zerodha_api_key: el("kite-key-input").value || null,
    zerodha_api_secret: el("kite-secret-input").value || null,
    zerodha_request_token: el("kite-req-token-input").value || null,
    zerodha_access_token: el("kite-access-token-input").value || null,
  };
  el("creds-feedback").textContent = "Saving session credentials...";
  try {
    const resp = await fetch("/api/brokers/credentials", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (resp.status === 401) {
      el("auth-modal").classList.remove("hidden");
      throw new Error("Terminal locked — unlock with APP_PASSWORD first.");
    }
    const res = await resp.json();
    if (!resp.ok) throw new Error(res.detail || "Failed to save credentials");
    await loadBrokerStatus();
    el("creds-feedback").textContent = "Session credentials saved cleanly (RAM only).";
  } catch (err) {
    el("creds-feedback").textContent = `Credential error: ${err.message}`;
  }
}

async function loadZerodhaNfoContracts() {
  const strip = el("nfo-strip");
  strip.classList.remove("hidden");
  const underlying = state.selectedTicker.includes("BANK") ? "BANKNIFTY" : "NIFTY";
  strip.innerHTML = `<span class="tape-loading">Loading ${underlying} NFO contracts from Zerodha Kite...</span>`;
  try {
    const resp = await fetch(`/api/brokers/zerodha/nfo-contracts?underlying=${underlying}&limit=20`);
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || "Unable to load NFO contracts");
    strip.innerHTML = data.contracts.map((c) => `
      <button class="nfo-chip" data-nfo-sym="${escapeHtml(c.tradingsymbol)}" data-nfo-lot="${c.lot_size}">
        ${escapeHtml(c.tradingsymbol)} · Lot ${c.lot_size} · ${escapeHtml(c.expiry)}
      </button>
    `).join("");
    strip.querySelectorAll(".nfo-chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        el("exec-exchange").value = "NFO";
        el("exec-product").value = "NRML";
        el("exec-symbol").value = btn.dataset.nfoSym;
        el("exec-qty").value = btn.dataset.nfoLot;
      });
    });
  } catch (err) {
    strip.innerHTML = `<span class="down-text">${escapeHtml(err.message)} — Connect Zerodha API Key + Access Token in ⚙ API KEYS first.</span>`;
  }
}

async function loadExecutions() {
  try {
    const resp = await fetch("/api/executions");
    const data = await resp.json();
    const tbody = el("exec-log-tbody");
    const items = data.items || [];
    if (!items.length) return;
    tbody.innerHTML = items.map((t) => {
      const sideCls = t.side === "BUY" ? "up" : "down";
      return `
        <tr>
          <td>${escapeHtml(t.id)}</td>
          <td>${escapeHtml(t.broker)} (${escapeHtml(t.product)})</td>
          <td>${escapeHtml(t.strategy)}</td>
          <td>${escapeHtml(t.symbol)}</td>
          <td><span class="scanner-dir ${sideCls}">${escapeHtml(t.side)}</span></td>
          <td>${escapeHtml(t.quantity)}</td>
          <td>${t.entry_price} / SL ${t.stop_loss} / TP ${t.take_profit}</td>
          <td class="cyan">${escapeHtml(t.status)}</td>
        </tr>
      `;
    }).join("");
  } catch {
    // ignore
  }
}

async function submitQuantOrder() {
  const tp = state.data ? state.data.trade_plan : null;
  if (!tp) return;
  const confirmLive = el("exec-arm-live").checked;
  const body = {
    broker: state.broker,
    ticker: state.selectedTicker,
    side: el("exec-side").value,
    quantity: Number(el("exec-qty").value),
    strategy: state.strategy,
    entry_price: tp.entry_price,
    stop_loss: tp.stop_loss,
    take_profit: tp.take_profit_1,
    risk_pct: state.riskPct,
    tradingsymbol: el("exec-symbol").value.trim() || null,
    exchange: el("exec-exchange").value,
    product: el("exec-product").value,
    order_type: el("exec-order-type").value,
    coindcx_quote: el("exec-symbol").value.trim().endsWith("INR") ? "INR" : "USDT",
    confirm_live: confirmLive,
  };
  try {
    const resp = await fetch("/api/execute", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (resp.status === 401) {
      el("auth-modal").classList.remove("hidden");
      throw new Error("Terminal locked — unlock with APP_PASSWORD first.");
    }
    const res = await resp.json();
    if (!resp.ok) throw new Error(res.detail || "Order failed");
    setBanner(`Order ${res.ticket.id} (${res.ticket.broker} ${res.ticket.side} ${res.ticket.symbol}) -> ${res.ticket.status}`);
    showToast(`Order ${res.ticket.id}`, `${res.ticket.broker} ${res.ticket.side} ${res.ticket.symbol} · ${res.ticket.status}`, "success");
    await loadExecutions();
    if (body.broker === "PAPER") await loadPaperPortfolio(false);
  } catch (err) {
    setBanner(`Execution error: ${err.message}`, true);
    showToast("Order Failed", err.message, "error");
  }
}

async function quickPaperSuggestion() {
  if (!state.data || !state.data.trade_plan) return;
  const tp = state.data.trade_plan;
  const pm = computePositionMetrics(
    tp.entry_price,
    tp.stop_loss,
    tp.take_profit_1,
    tp.take_profit_2,
    state.selectedMarket,
    state.selectedTicker,
    state.calcMode,
    state.calcAmount || state.capital,
    state.calcRiskPct || state.riskPct
  );
  const qty = pm.qty > 0 ? pm.qty : Math.max(0.0001, tp.recommended_units);
  const side = tp.side === "SHORT" ? "SELL" : "BUY";
  const body = {
    broker: "PAPER",
    ticker: state.selectedTicker,
    side,
    quantity: Math.max(0.0001, qty),
    strategy: state.strategy,
    entry_price: tp.entry_price,
    stop_loss: tp.stop_loss,
    take_profit: tp.take_profit_1,
    risk_pct: state.riskPct,
    tradingsymbol: state.selectedTicker,
    exchange: state.selectedMarket === "INDIA" ? "NSE" : state.selectedMarket,
    product: state.selectedMarket === "CRYPTO" ? "SPOT" : "MIS",
    order_type: "MARKET",
    confirm_live: false,
  };
  try {
    const resp = await fetch("/api/execute", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (resp.status === 401) {
      el("auth-modal").classList.remove("hidden");
      throw new Error("Terminal locked — unlock with APP_PASSWORD first.");
    }
    const res = await resp.json();
    if (!resp.ok) throw new Error(res.detail || "Paper trade failed");
    setBanner(`Live Paper Position Opened: ${res.ticket.side} ${res.ticket.quantity} ${res.ticket.symbol} @ ${res.ticket.entry_price} (SL ${res.ticket.stop_loss} | TP ${res.ticket.take_profit})`);
    showToast(
      `Paper ${res.ticket.side} Opened`,
      `${res.ticket.quantity} ${res.ticket.symbol} @ ${res.ticket.entry_price} (SL ${res.ticket.stop_loss} · TP ${res.ticket.take_profit})`,
      "success",
      "View Portfolio →",
      () => switchSection("BROKER"),
    );
    await loadExecutions();
    await loadPaperPortfolio(false);
  } catch (err) {
    setBanner(`Paper trade error: ${err.message}`, true);
    showToast("Paper Trade Failed", err.message, "error");
  }
}

async function loadPaperPortfolio(refresh = true) {
  try {
    const resp = await fetch(`/api/paper/portfolio?refresh=${refresh ? "true" : "false"}`);
    const p = await resp.json();
    state.paperPortfolio = p;

    el("pp-equity").textContent = `${formatNum(p.total_equity, 2)} (${formatSignedPct(p.return_pct)})`;
    const unrlEl = el("pp-unrl");
    unrlEl.textContent = `${p.unrealized_pnl >= 0 ? "+" : ""}${formatNum(p.unrealized_pnl, 2)}`;
    unrlEl.className = p.unrealized_pnl >= 0 ? "up-text" : "down-text";

    const realEl = el("pp-real");
    realEl.textContent = `${p.realized_pnl >= 0 ? "+" : ""}${formatNum(p.realized_pnl, 2)}`;
    realEl.className = p.realized_pnl >= 0 ? "up-text" : "down-text";

    el("pp-win").textContent = p.win_pct !== null
      ? `${p.win_pct.toFixed(1)}% (${p.closed_trades_count})`
      : `N/A (${p.closed_trades_count})`;

    const open = p.open_positions || [];
    if (el("mkt-paper-pill")) {
      el("mkt-paper-pill").textContent = `PAPER EQ: ${formatNum(p.total_equity, 0)} (${formatSignedPct(p.return_pct)}) · ${open.length} OPEN`;
    }

    const tbody = el("paper-open-tbody");
    if (!open.length) {
      tbody.innerHTML = `<tr><td colspan="9" class="scanner-empty">No open paper positions. Click <strong>⚡ PAPER TRADE</strong> on any signal or F&amp;O strategy!</td></tr>`;
    } else {
      tbody.innerHTML = "";
      open.forEach((pos) => {
        const isFno = pos.instrument_type === "FNO";
        const sideCls = pos.side === "BUY" ? "up" : "down";
        const pnlCls = pos.unrealized_pnl >= 0 ? "up-text" : "down-text";
        const dec = pos.entry_price < 10 ? 4 : 2;
        const legsTitle = isFno && pos.legs ? pos.legs.map((l) => `${l.side} ${l.symbol}`).join(" | ") : "";
        const beTag = !isFno && pos.breakeven_locked ? ` <span class="mini-rule pass">BE LOCKED</span>` : "";
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td>${escapeHtml(pos.id)}</td>
          <td title="${escapeHtml(legsTitle)}"><strong>${escapeHtml(pos.symbol)}</strong>${isFno ? ` <span class="mini-rule pass">F&amp;O</span>` : ""}${beTag}</td>
          <td><span class="scanner-dir ${sideCls}">${escapeHtml(pos.side)}</span></td>
          <td>${isFno ? `${pos.lots} lot(s)` : pos.quantity}</td>
          <td>${formatNum(pos.entry_price, dec)}</td>
          <td>${formatNum(pos.live_price, dec)}</td>
          <td>${isFno ? `MaxL: ${escapeHtml(String(pos.max_loss))}` : `${formatNum(pos.stop_loss, dec)} / ${formatNum(pos.take_profit, dec)}`}</td>
          <td class="${pnlCls}">${pos.unrealized_pnl >= 0 ? "+" : ""}${formatNum(pos.unrealized_pnl, 2)} (${formatSignedPct(pos.unrealized_pnl_pct)})</td>
          <td><button class="action-btn close-pos-btn" data-pos-id="${escapeHtml(pos.id)}">CLOSE @ LIVE</button></td>
        `;
        tr.querySelector(".close-pos-btn").addEventListener("click", () => closePaperPos(pos.id));
        tbody.appendChild(tr);
      });
    }

    if (p.newly_closed && p.newly_closed.length) {
      await loadExecutions();
    }
  } catch {
    // ignore background poll errors
  }
}

async function closePaperPos(posId) {
  try {
    const resp = await fetch("/api/paper/close", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ position_id: posId }),
    });
    const res = await resp.json();
    if (!resp.ok) throw new Error(res.detail || "Close failed");
    const c = res.closed;
    setBanner(`Closed ${c.symbol} @ ${c.exit_price} | Realized P&L: ${c.realized_pnl >= 0 ? "+" : ""}${c.realized_pnl} (${c.realized_pnl_pct}%)`);
    await loadPaperPortfolio(false);
    await loadExecutions();
  } catch (err) {
    setBanner(`Close error: ${err.message}`, true);
  }
}

async function resetPaperAccount() {
  const cap = Number(el("capital-input").value) || 100000;
  await fetch("/api/paper/reset", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ starting_capital: cap }),
  });
  setBanner(`Paper trading account reset to ${formatNum(cap, 0)}.`);
  await loadPaperPortfolio(false);
  await loadExecutions();
}

function toggleChartFullscreen() {
  const panel = el("price-chart-panel");
  state.chartFullscreen = !state.chartFullscreen;
  panel.classList.toggle("chart-fullscreen", state.chartFullscreen);
  el("fullscreen-chart-btn").textContent = state.chartFullscreen ? "✕ EXIT FULLSCREEN" : "⛶ FULLSCREEN";

  if (state.chartFullscreen && panel.requestFullscreen) {
    panel.requestFullscreen().catch(() => {});
  } else if (!state.chartFullscreen && document.fullscreenElement && document.exitFullscreen) {
    document.exitFullscreen().catch(() => {});
  }
  // Force TradingView / Quant Canvas resize
  state.tvKey = "";
  setTimeout(() => renderActiveChartView(), 80);
}

/* Interactive 3D-Projected Global Earth & Country Photo News */
const EARTH_CONTINENT_POLYS = [
  // North America
  [[68,-165],[70,-135],[60,-95],[48,-55],[25,-80],[15,-88],[20,-105],[35,-122],[55,-135],[68,-165]],
  // South America
  [[10,-75],[5,-52],[-8,-35],[-23,-42],[-52,-68],[-40,-73],[-15,-75],[10,-75]],
  // Europe
  [[36,-9],[44,-9],[51,2],[58,5],[70,25],[60,40],[45,38],[40,26],[37,14],[36,-9]],
  // Africa
  [[35,-6],[31,32],[12,48],[-10,40],[-34,20],[-18,12],[5,5],[15,-17],[35,-6]],
  // Asia
  [[42,28],[65,45],[72,100],[65,165],[45,142],[24,120],[10,104],[1,103],[8,77],[22,68],[28,48],[42,28]],
  // Australia
  [[-12,130],[-18,146],[-36,150],[-34,116],[-20,118],[-12,130]],
];

function projectGlobePoint(latDeg, lonDeg, rotLonDeg, rotLatDeg, cx, cy, r) {
  const lat = (latDeg * Math.PI) / 180;
  const lon = ((lonDeg + rotLonDeg) * Math.PI) / 180;
  const tilt = (rotLatDeg * Math.PI) / 180;

  const x = Math.cos(lat) * Math.sin(lon);
  const y0 = Math.sin(lat);
  const z0 = Math.cos(lat) * Math.cos(lon);

  const y = y0 * Math.cos(tilt) - z0 * Math.sin(tilt);
  const z = y0 * Math.sin(tilt) + z0 * Math.cos(tilt);

  return { sx: cx + x * r, sy: cy - y * r, z };
}

function drawEarthGlobe() {
  const canvas = el("earth-canvas");
  if (!canvas) return;
  const rect = canvas.parentElement.getBoundingClientRect();
  const size = Math.max(240, Math.floor(rect.width));
  const dpr = window.devicePixelRatio || 1;
  canvas.width = size * dpr;
  canvas.height = size * dpr;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const cx = size / 2;
  const cy = size / 2;
  const r = size * 0.43;

  ctx.clearRect(0, 0, size, size);

  // Ocean Sphere
  const grad = ctx.createRadialGradient(cx - r * 0.3, cy - r * 0.3, r * 0.15, cx, cy, r);
  grad.addColorStop(0, "#122b47");
  grad.addColorStop(0.65, "#091626");
  grad.addColorStop(1, "#040911");
  ctx.fillStyle = grad;
  ctx.beginPath();
  ctx.arc(cx, cy, r, 0, Math.PI * 2);
  ctx.fill();

  ctx.strokeStyle = "rgba(0, 210, 255, 0.32)";
  ctx.lineWidth = 1.4;
  ctx.stroke();

  // Graticule lines
  ctx.strokeStyle = "rgba(0, 210, 255, 0.10)";
  ctx.lineWidth = 0.8;
  for (let lon = -150; lon <= 180; lon += 30) {
    ctx.beginPath();
    let started = false;
    for (let lat = -85; lat <= 85; lat += 6) {
      const p = projectGlobePoint(lat, lon, state.earthRotLon, state.earthRotLat, cx, cy, r);
      if (p.z > 0) {
        if (!started) { ctx.moveTo(p.sx, p.sy); started = true; }
        else ctx.lineTo(p.sx, p.sy);
      } else {
        started = false;
      }
    }
    ctx.stroke();
  }
  for (let lat = -60; lat <= 60; lat += 30) {
    ctx.beginPath();
    let started = false;
    for (let lon = -180; lon <= 180; lon += 6) {
      const p = projectGlobePoint(lat, lon, state.earthRotLon, state.earthRotLat, cx, cy, r);
      if (p.z > 0) {
        if (!started) { ctx.moveTo(p.sx, p.sy); started = true; }
        else ctx.lineTo(p.sx, p.sy);
      } else {
        started = false;
      }
    }
    ctx.stroke();
  }

  // Simplified continents
  ctx.fillStyle = "rgba(38, 86, 128, 0.45)";
  ctx.strokeStyle = "rgba(0, 210, 255, 0.32)";
  ctx.lineWidth = 0.9;
  EARTH_CONTINENT_POLYS.forEach((poly) => {
    const visiblePts = poly.map(([la, lo]) => projectGlobePoint(la, lo, state.earthRotLon, state.earthRotLat, cx, cy, r));
    if (visiblePts.filter((p) => p.z > -0.15).length < 3) return;
    ctx.beginPath();
    visiblePts.forEach((p, idx) => {
      const clampX = cx + Math.max(-r, Math.min(r, p.sx - cx));
      const clampY = cy + Math.max(-r, Math.min(r, p.sy - cy));
      if (idx === 0) ctx.moveTo(clampX, clampY);
      else ctx.lineTo(clampX, clampY);
    });
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
  });

  // Country Market Pins
  state.earthPins = [];
  const regions = (state.earthData && state.earthData.regions) || [];
  regions.forEach((reg) => {
    const p = projectGlobePoint(reg.lat, reg.lon, state.earthRotLon, state.earthRotLat, cx, cy, r);
    if (p.z <= 0.05) return;
    const isSel = reg.id === state.earthCountry;
    const col = reg.change_pct >= 0.2 ? "#00e676" : reg.change_pct <= -0.2 ? "#ff4d6d" : "#ff9f1c";

    if (isSel) {
      ctx.strokeStyle = "#00d2ff";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(p.sx, p.sy, 11, 0, Math.PI * 2);
      ctx.stroke();
    }

    ctx.fillStyle = col;
    ctx.beginPath();
    ctx.arc(p.sx, p.sy, isSel ? 6 : 4.5, 0, Math.PI * 2);
    ctx.fill();

    ctx.font = "bold 9.5px JetBrains Mono, monospace";
    ctx.fillStyle = "#e6edf5";
    ctx.fillText(`${reg.flag} ${reg.change_pct >= 0 ? "+" : ""}${reg.change_pct.toFixed(1)}%`, p.sx + 7, p.sy + 3);
    state.earthPins.push({ id: reg.id, x: p.sx, y: p.sy });
  });
}

function initEarthGlobe() {
  const canvas = el("earth-canvas");
  if (!canvas) return;
  let dragging = false;
  let lastX = 0;
  let lastY = 0;
  let moved = false;

  const startDrag = (x, y) => { dragging = true; moved = false; lastX = x; lastY = y; };
  const moveDrag = (x, y) => {
    if (!dragging) return;
    const dx = x - lastX;
    const dy = y - lastY;
    if (Math.abs(dx) + Math.abs(dy) > 3) moved = true;
    state.earthRotLon += dx * 0.45;
    state.earthRotLat = Math.max(-55, Math.min(55, state.earthRotLat + dy * 0.35));
    lastX = x;
    lastY = y;
    drawEarthGlobe();
  };
  const endDrag = (x, y) => {
    if (!dragging) return;
    dragging = false;
    if (!moved) {
      const rect = canvas.getBoundingClientRect();
      const cx = x - rect.left;
      const cy = y - rect.top;
      let hit = null;
      let minDist = 22;
      state.earthPins.forEach((pin) => {
        const d = Math.hypot(pin.x - cx, pin.y - cy);
        if (d < minDist) { minDist = d; hit = pin.id; }
      });
      if (hit) loadGlobalEarth(hit, false);
    }
  };

  canvas.addEventListener("mousedown", (e) => startDrag(e.clientX, e.clientY));
  window.addEventListener("mousemove", (e) => moveDrag(e.clientX, e.clientY));
  window.addEventListener("mouseup", (e) => endDrag(e.clientX, e.clientY));
  canvas.addEventListener("touchstart", (e) => {
    if (e.touches[0]) startDrag(e.touches[0].clientX, e.touches[0].clientY);
  }, { passive: true });
  canvas.addEventListener("touchmove", (e) => {
    if (e.touches[0]) moveDrag(e.touches[0].clientX, e.touches[0].clientY);
  }, { passive: true });
  canvas.addEventListener("touchend", (e) => {
    if (e.changedTouches[0]) endDrag(e.changedTouches[0].clientX, e.changedTouches[0].clientY);
  });

  setInterval(() => {
    if (state.earthSpin && !dragging && state.earthData) {
      state.earthRotLon = (state.earthRotLon + 0.35) % 360;
      drawEarthGlobe();
    }
  }, 60);
}

function renderHomeSectorMood(data) {
  const list = el("home-sector-mood-list");
  if (!list) return;
  const summary = data.sector_summary || {};
  const entries = Object.entries(summary);
  if (!entries.length) return;

  const avgScore = entries.reduce((acc, [, info]) => acc + Number(info.score_pct || 0), 0) / entries.length;
  const overallCond = avgScore >= 10 ? "BULLISH" : avgScore <= -10 ? "BEARISH" : "NEUTRAL";
  const badge = el("home-mood-badge");
  if (badge) {
    badge.textContent = overallCond;
    badge.className = `news-cond-badge ${overallCond === "BULLISH" ? "cond-bullish" : overallCond === "BEARISH" ? "cond-bearish" : "cond-neutral"}`;
  }
  const scoreEl = el("home-mood-score");
  if (scoreEl) {
    scoreEl.textContent = `${avgScore >= 0 ? "+" : ""}${avgScore.toFixed(1)} (${overallCond})`;
    scoreEl.className = overallCond === "BULLISH" ? "up-text" : overallCond === "BEARISH" ? "down-text" : "amber";
  }
  const barEl = el("home-mood-bar");
  if (barEl) {
    const pct = Math.max(5, Math.min(95, 50 + avgScore * 0.8));
    barEl.style.width = `${pct}%`;
    barEl.style.background = overallCond === "BULLISH"
      ? "linear-gradient(90deg, #00b894, #00e676)"
      : overallCond === "BEARISH"
      ? "linear-gradient(90deg, #ff4d6d, #ff758f)"
      : "linear-gradient(90deg, #f4c430, #ff9f1c)";
  }

  list.innerHTML = entries.map(([sec, info]) => {
    const s = Number(info.score_pct || 0);
    const pct = Math.max(8, Math.min(96, 50 + s * 0.9));
    const cls = info.condition === "BULLISH" ? "up-text" : info.condition === "BEARISH" ? "down-text" : "amber";
    const fillCls = info.condition === "BULLISH" ? "fill-up" : info.condition === "BEARISH" ? "fill-down" : "fill-neutral";
    return `
      <button class="mood-sector-row" data-mood-sec="${escapeHtml(sec)}">
        <span class="mood-sec-name">${escapeHtml(sec)}</span>
        <span class="mood-bar-track"><i class="mood-bar-fill ${fillCls}" style="width:${pct}%"></i></span>
        <strong class="${cls}">${s >= 0 ? "+" : ""}${s.toFixed(1)}</strong>
      </button>
    `;
  }).join("");

  list.querySelectorAll("[data-mood-sec]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.newsSector = btn.dataset.moodSec;
      el("news-sector-tabs").querySelectorAll("[data-news-sector]").forEach((b) => {
        b.classList.toggle("active", b.dataset.newsSector === state.newsSector);
      });
      switchSection("NEWS");
      loadSectorNews(false);
    });
  });
}

function renderHomeGlobalMarkets(data) {
  const grid = el("home-global-grid");
  const strip = el("home-booming-strip");
  const meta = el("home-global-meta");
  if (!grid || !strip) return;

  if (meta) {
    meta.textContent = `Updated ${data.updated_at} · Live quotes across ${(data.regions || []).length} major global regions`;
  }

  const leaders = (data.booming_leaderboard || []).slice(0, 3);
  strip.innerHTML = leaders.length
    ? leaders.map((reg, idx) => {
        const cls = reg.change_pct >= 0 ? "up-text" : "down-text";
        return `
          <button class="boom-pill" data-global-tk="${escapeHtml(reg.index_ticker)}">
            <span class="amber">#${idx + 1} HOT</span>
            <strong>${escapeHtml(reg.flag)} ${escapeHtml(reg.country)}</strong>
            <span class="boom-idx">${escapeHtml(reg.index_name)}</span>
            <strong class="${cls}">${formatSignedPct(reg.change_pct)}</strong>
          </button>
        `;
      }).join("")
    : `<span class="tape-loading">Waiting for live global leaderboard...</span>`;

  const regions = data.regions || [];
  grid.innerHTML = regions.map((reg) => {
    const chg = Number(reg.change_pct || 0);
    const chgCls = chg >= 0 ? "up-text" : "down-text";
    const statusKey = String(reg.status || "FLAT").toLowerCase();
    const px = reg.price !== null && reg.price !== undefined ? formatNum(reg.price, reg.price < 10 ? 4 : 2) : "N/A";
    return `
      <button class="global-mkt-card" data-global-tk="${escapeHtml(reg.index_ticker)}">
        <div class="gmc-top">
          <span class="gmc-flag">${escapeHtml(reg.flag)}</span>
          <span class="mkt-status-chip ${escapeHtml(statusKey)}">${escapeHtml(reg.status || "FLAT")}</span>
        </div>
        <strong class="gmc-country">${escapeHtml(reg.country)}</strong>
        <span class="gmc-index">${escapeHtml(reg.index_name)}</span>
        <div class="gmc-bottom">
          <span class="gmc-px">${px}</span>
          <strong class="${chgCls}">${formatSignedPct(chg)}</strong>
        </div>
      </button>
    `;
  }).join("");

  const bindJump = (container) => {
    container.querySelectorAll("[data-global-tk]").forEach((btn) => {
      btn.addEventListener("click", () => {
        selectInstrument(btn.dataset.globalTk, null, false, true);
      });
    });
  };
  bindJump(strip);
  bindJump(grid);
}

async function loadGlobalEarth(countryId = "INDIA", refresh = false) {
  state.earthCountry = countryId;
  try {
    const resp = await fetch(`/api/global-earth?country=${encodeURIComponent(countryId)}&refresh=${refresh ? "true" : "false"}`);
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || "Globe error");
    state.earthData = data;
    el("earth-meta").textContent = `Updated ${data.updated_at} · Click any pin or country button to inspect market & photo news`;
    renderGlobalEarthDetails(data);
    renderHomeGlobalMarkets(data);
    drawEarthGlobe();
  } catch (err) {
    el("earth-meta").textContent = `Earth feed unavailable: ${err.message}`;
  }
}

function openPhotoModal(article) {
  el("photo-modal-title").textContent = article.title || "";
  el("photo-modal-summary").textContent = article.summary || "Click below to read the full report.";
  el("photo-modal-meta").textContent = `${article.publisher || "Wire"} · ${article.published_at || "Recent"}`;
  const sent = el("photo-modal-sent");
  sent.textContent = `${article.sentiment_label} (${article.sentiment_score >= 0 ? "+" : ""}${article.sentiment_score})`;
  sent.className = `sent-tag ${article.sentiment_label === "BULLISH" ? "cond-bullish" : article.sentiment_label === "BEARISH" ? "cond-bearish" : "cond-neutral"}`;

  const img = el("photo-modal-img");
  if (article.image_url) {
    img.src = safeHttpUrl(article.image_url);
    img.style.display = "block";
  } else {
    img.style.display = "none";
  }
  const link = el("photo-modal-link");
  const safe = safeHttpUrl(article.url);
  if (safe) {
    link.href = safe;
    link.style.display = "inline-block";
  } else {
    link.style.display = "none";
  }
  el("photo-modal").classList.remove("hidden");
}

function renderGlobalEarthDetails(data) {
  const pillsWrap = el("earth-country-pills");
  pillsWrap.innerHTML = "";
  (data.regions || []).forEach((reg) => {
    const btn = document.createElement("button");
    btn.className = `earth-pill ${reg.id === data.selected_country.id ? "active" : ""}`;
    const cls = reg.change_pct >= 0 ? "up-text" : "down-text";
    btn.innerHTML = `${escapeHtml(reg.flag)} ${escapeHtml(reg.country)} <span class="${cls}">${formatSignedPct(reg.change_pct)}</span>`;
    btn.addEventListener("click", () => loadGlobalEarth(reg.id, false));
    pillsWrap.appendChild(btn);
  });

  const boomWrap = el("boom-cards");
  boomWrap.innerHTML = "";
  (data.booming_leaderboard || []).forEach((reg, idx) => {
    const card = document.createElement("div");
    card.className = "boom-card";
    const cls = reg.change_pct >= 0 ? "up-text" : "down-text";
    card.innerHTML = `
      <span class="amber">#${idx + 1}</span>
      <strong>${escapeHtml(reg.country)}</strong>
      <span>${escapeHtml(reg.index_name)}</span>
      <strong class="${cls}">${formatSignedPct(reg.change_pct)}</strong>
      <span class="watch-mkt">${escapeHtml(reg.status)}</span>
    `;
    card.addEventListener("click", () => loadGlobalEarth(reg.id, false));
    boomWrap.appendChild(card);
  });

  const sel = data.selected_country;
  el("earth-country-badge").textContent = sel.flag;
  el("earth-country-name").textContent = `${sel.country} · ${sel.index_name} (${sel.index_ticker})`;
  const pxStr = sel.price !== null ? formatNum(sel.price, 2) : "N/A";
  el("earth-country-price").innerHTML = `${pxStr} · <strong class="${sel.change_pct >= 0 ? "up-text" : "down-text"}">${formatSignedPct(sel.change_pct)} (${escapeHtml(sel.status)})</strong>`;

  const grid = el("photo-news-grid");
  const photos = data.photo_news || [];
  if (!photos.length) {
    grid.innerHTML = `<div class="scanner-empty">No recent photo news returned for ${escapeHtml(sel.country)}.</div>`;
    return;
  }
  grid.innerHTML = "";
  photos.forEach((art) => {
    const card = document.createElement("article");
    card.className = "photo-card";
    const safeImg = safeHttpUrl(art.image_url);
    const thumbHtml = safeImg
      ? `<img class="photo-thumb" src="${safeImg}" alt="" loading="lazy" />`
      : `<div class="photo-thumb-fallback">${escapeHtml(sel.country.toUpperCase())} MARKET WIRE</div>`;
    const tagCls = art.sentiment_label === "BULLISH" ? "cond-bullish" : art.sentiment_label === "BEARISH" ? "cond-bearish" : "cond-neutral";
    card.innerHTML = `
      ${thumbHtml}
      <div class="photo-card-body">
        <div class="news-item-top">
          <span class="news-meta">${escapeHtml(art.publisher)}</span>
          <span class="sent-tag ${tagCls}">${escapeHtml(art.sentiment_label)}</span>
        </div>
        <div class="photo-card-title">${escapeHtml(art.title)}</div>
      </div>
    `;
    card.addEventListener("click", () => openPhotoModal(art));
    grid.appendChild(card);
  });
}

/* ================================================================
   Futures & Options (F&O) Strategy Workbench & Interactive Payoff
   ================================================================ */
function getSelectedFnoStrategy() {
  if (!state.fnoData || !state.fnoData.strategies || !state.fnoData.strategies.length) return null;
  return (
    state.fnoData.strategies.find((s) => s.id === state.fnoSelectedStrategyId) ||
    state.fnoData.strategies.find((s) => s.recommended) ||
    state.fnoData.strategies[0]
  );
}

function renderStrategyComparisonBar(rows, autoSelected) {
  const bar = el("strategy-compare-bar");
  if (!bar) return;
  if (!rows || !rows.length) {
    bar.innerHTML = `<span class="panel-meta">No strategy comparison available yet.</span>`;
    return;
  }
  const shortName = {
    CRYPTO_TREND_PRO: "Trend Pro",
    CONFLUENCE_TREND_MOMENTUM: "SuperTrend",
    MEAN_REVERSION_VWAP_RSI: "Mean Rev",
    BREAKOUT_VOLATILITY_SQUEEZE: "Vol Squeeze",
  };
  bar.innerHTML = `<span class="cmp-title">${autoSelected ? "★ AUTO-BEST RANKING:" : "STRATEGY RANKING:"}</span>` + rows.map((r) => {
    const cls = r.selected ? "selected" : r.profitable ? "good" : "weak";
    const lbl = shortName[r.strategy] || r.strategy;
    return `
      <button class="strat-cmp-chip ${cls}" data-pick-strat="${escapeHtml(r.strategy)}" title="Click to switch to ${escapeHtml(r.strategy)} (${r.strategy_trades} trades)">
        <strong>${r.selected ? "★ " : ""}${escapeHtml(lbl)}</strong>
        <span>PF ${Number(r.profit_factor || 0).toFixed(2)}</span>
        <span class="${r.ls_cum_ret_pct >= 0 ? "up-text" : "down-text"}">${formatSignedPct(r.ls_cum_ret_pct, 1)}</span>
      </button>
    `;
  }).join("");

  bar.querySelectorAll("[data-pick-strat]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.pickStrat;
      state.strategy = target;
      el("strategy-select").value = target;
      if (el("screener-strategy-select")) el("screener-strategy-select").value = target;
      if (el("home-stat-strategy")) el("home-stat-strategy").textContent = target;
      selectInstrument(state.selectedTicker, state.selectedMarket);
    });
  });
}

async function loadFnoStrategies(ticker, market = null, refresh = false) {
  if (!ticker) return;
  const reqId = (state.fnoReqId || 0) + 1;
  state.fnoReqId = reqId;
  const specEl = el("fno-spec-badge");
  const tabsEl = el("fno-strategy-tabs");
  if (specEl) specEl.textContent = `Computing daily Black-Scholes Greeks, 6 F&O strategies & Option Chain for ${ticker}...`;
  if (tabsEl && (!state.fnoData || state.fnoData.ticker !== String(ticker).trim().toUpperCase())) {
    tabsEl.innerHTML = `<div class="scanner-empty">Loading live F&amp;O strategies for ${escapeHtml(ticker)}...</div>`;
  }

  try {
    const params = new URLSearchParams({
      ticker: String(ticker).trim().toUpperCase(),
      expiry_days: String(state.fnoExpiryDays),
      lots: String(state.fnoLots),
      interval: "1d",
      strategy: state.strategy,
      refresh: refresh ? "true" : "false",
    });
    if (market) params.set("market", market);

    const resp = await fetch(`/api/fno/strategies?${params.toString()}`);
    const payload = await resp.json();
    if (!resp.ok) throw new Error(payload.detail || "F&O calculation error");
    if (reqId !== state.fnoReqId) return; // Discard stale response from earlier rapid click

    state.fnoData = payload;
    if (
      !state.fnoSelectedStrategyId ||
      !payload.strategies.some((s) => s.id === state.fnoSelectedStrategyId)
    ) {
      state.fnoSelectedStrategyId = payload.recommended_strategy_id || payload.strategies[0]?.id;
    }
    renderFnoPanel(payload);
    renderFnoComparisonTable(payload);
    renderFnoOptionChain(payload);
  } catch (err) {
    if (reqId !== state.fnoReqId) return;
    if (specEl) specEl.textContent = `F&O unavailable: ${err.message}`;
    showToast("F&O Load Failed", err.message, "error");
  }
}

function renderFnoOptionChain(data) {
  const tbody = el("fno-chain-tbody");
  if (!tbody || !data) return;
  const chain = data.option_chain || [];
  if (!chain.length) {
    tbody.innerHTML = `<tr><td colspan="9" class="scanner-empty">Option Chain unavailable for this symbol.</td></tr>`;
    return;
  }
  const cur = data.spec?.currency || "$";
  tbody.innerHTML = "";
  chain.forEach((row) => {
    const dec = row.strike < 10 ? 4 : 2;
    const tr = document.createElement("tr");
    if (row.is_atm) tr.className = "fno-atm-row";
    tr.innerHTML = `
      <td><button class="action-btn chain-buy-btn" data-side="BUY" data-type="CE" data-sym="${escapeHtml(row.call.symbol)}" data-px="${row.call.price}">Buy CE</button></td>
      <td class="down-text">${cur}${formatNum(row.call.theta, 2)}</td>
      <td class="up-text">+${row.call.delta}</td>
      <td><strong>${cur}${formatNum(row.call.price, dec)}</strong></td>
      <td style="text-align:center;"><strong>${cur}${formatNum(row.strike, dec)}</strong>${row.is_atm ? ` <span class="fsc-rec">ATM</span>` : ""}</td>
      <td><strong>${cur}${formatNum(row.put.price, dec)}</strong></td>
      <td class="down-text">${row.put.delta}</td>
      <td class="down-text">${cur}${formatNum(row.put.theta, 2)}</td>
      <td><button class="action-btn chain-buy-btn" data-side="BUY" data-type="PE" data-sym="${escapeHtml(row.put.symbol)}" data-px="${row.put.price}">Buy PE</button></td>
    `;
    tr.querySelectorAll(".chain-buy-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const px = Number(btn.dataset.px);
        const sym = btn.dataset.sym;
        const optType = btn.dataset.type;
        const qty = Number(data.qty || data.spec?.lot_size || 1);
        try {
          const resp = await fetch("/api/execute", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              broker: "PAPER",
              ticker: data.ticker,
              side: "BUY",
              quantity: Math.max(0.0001, qty),
              strategy: `OPT_CHAIN_${optType}`,
              entry_price: Math.max(0.01, px),
              stop_loss: Math.max(0.001, Number((px * 0.65).toFixed(4))),
              take_profit: Number((px * 1.65).toFixed(4)),
              risk_pct: state.riskPct,
              tradingsymbol: sym,
              exchange: data.spec.exchange,
              product: "NRML",
              order_type: "MARKET",
              confirm_live: false,
            }),
          });
          const res = await resp.json();
          if (!resp.ok) throw new Error(res.detail || "Option paper trade failed");
          showToast(
            `Option Paper Buy Opened`,
            `${sym} (${qty} qty @ ${cur}${formatNum(px, dec)})`,
            "success",
            "View Portfolio →",
            () => switchSection("BROKER"),
          );
          if (el("fno-exec-feedback")) el("fno-exec-feedback").textContent = `✓ Bought ${sym} in Paper Portfolio`;
          await loadExecutions();
          await loadPaperPortfolio(false);
        } catch (err) {
          showToast("Option Trade Failed", err.message, "error");
        }
      });
    });
    tbody.appendChild(tr);
  });
}

function renderFnoPanel(data) {
  if (!data || !data.spec) return;
  const cur = data.spec.currency || "$";
  const spotDec = data.spot < 10 ? 4 : 2;
  const specEl = el("fno-spec-badge");
  if (specEl) {
    specEl.textContent = `${data.spec.exchange} · ${data.spec.root} Spot ${cur}${formatNum(data.spot, spotDec)} · Lot ${data.spec.lot_size} × ${data.lots} = ${data.qty} · IV ${data.iv_pct}% · Exp ${data.expiry_code}`;
  }

  const tabs = el("fno-strategy-tabs");
  if (tabs) {
    tabs.innerHTML = "";
    (data.strategies || []).forEach((s) => {
      const isActive = s.id === (getSelectedFnoStrategy()?.id || "");
      const biasCls = s.bias === "BULLISH" ? "up-text" : s.bias === "BEARISH" ? "down-text" : s.bias === "VOLATILE" ? "amber" : "cyan";
      const mpTxt = s.max_profit === "UNLIMITED" ? "UNLIM." : `${cur}${formatNum(s.max_profit, 0)}`;
      const mlTxt = s.max_loss === "UNLIMITED" ? "UNLIM." : `${cur}${formatNum(s.max_loss, 0)}`;
      const btn = document.createElement("button");
      btn.className = `fno-strat-card ${isActive ? "active" : ""} ${s.recommended ? "recommended" : ""}`;
      btn.innerHTML = `
        <div class="fsc-top">
          <span class="fsc-cat">${escapeHtml(s.category)}</span>
          ${s.recommended ? `<span class="fsc-rec">★ BEST FIT</span>` : `<span class="${biasCls}">${escapeHtml(s.bias)}</span>`}
        </div>
        <strong class="fsc-name">${escapeHtml(s.name)}</strong>
        <div class="fsc-pnl">
          <span class="up-text">MaxP: ${mpTxt}</span>
          <span class="down-text">MaxL: ${mlTxt}</span>
        </div>
      `;
      btn.addEventListener("click", () => {
        state.fnoSelectedStrategyId = s.id;
        renderFnoPanel(data);
        renderFnoComparisonTable(data);
      });
      tabs.appendChild(btn);
    });
  }

  const sel = getSelectedFnoStrategy();
  if (!sel) return;

  if (el("fno-active-strat-name")) {
    el("fno-active-strat-name").textContent = `${data.spec.root} — ${sel.name} (${sel.bias})`;
  }
  if (el("fno-why-box")) {
    el("fno-why-box").innerHTML = `<strong>${escapeHtml(sel.summary)}</strong><br /><span class="panel-meta">Why use: ${escapeHtml(sel.why_use)}</span>`;
  }

  if (el("fno-m-margin")) el("fno-m-margin").textContent = `${cur}${formatNum(sel.estimated_margin, 0)}`;
  if (el("fno-m-maxp")) {
    el("fno-m-maxp").textContent = sel.max_profit === "UNLIMITED" ? "UNLIMITED" : `${cur}${formatNum(sel.max_profit, 0)}`;
  }
  if (el("fno-m-maxl")) {
    el("fno-m-maxl").textContent = sel.max_loss === "UNLIMITED" ? "UNLIMITED" : `${cur}${formatNum(sel.max_loss, 0)}`;
  }
  if (el("fno-m-pop")) el("fno-m-pop").textContent = `${Number(sel.pop_pct || 0).toFixed(1)}%`;
  if (el("fno-m-be")) {
    el("fno-m-be").textContent = (sel.breakevens || []).length
      ? sel.breakevens.map((b) => `${cur}${formatNum(b, b < 10 ? 4 : 0)}`).join(" / ")
      : "At Spot";
  }
  if (el("fno-m-rr")) el("fno-m-rr").textContent = sel.risk_reward_label;

  const g = sel.net_greeks || {};
  if (el("fno-g-delta")) el("fno-g-delta").textContent = `${g.delta >= 0 ? "+" : ""}${g.delta}`;
  if (el("fno-g-gamma")) el("fno-g-gamma").textContent = String(g.gamma);
  if (el("fno-g-theta")) {
    el("fno-g-theta").textContent = `${g.theta_daily >= 0 ? "+" : ""}${cur}${formatNum(g.theta_daily, 2)}`;
    el("fno-g-theta").className = g.theta_daily >= 0 ? "up-text" : "down-text";
  }
  if (el("fno-g-vega")) el("fno-g-vega").textContent = `${g.vega >= 0 ? "+" : ""}${cur}${formatNum(g.vega, 2)}`;

  const legsBody = el("fno-legs-tbody");
  if (legsBody) {
    legsBody.innerHTML = (sel.legs || []).map((l) => {
      const sideCls = l.side === "BUY" ? "up" : "down";
      const dec = l.premium < 10 ? 4 : 2;
      return `
        <tr>
          <td><span class="scanner-dir ${sideCls}">${escapeHtml(l.side)}</span></td>
          <td><strong>${escapeHtml(l.symbol)}</strong></td>
          <td>${escapeHtml(l.opt_type)}</td>
          <td>${cur}${formatNum(l.strike, l.strike < 10 ? 4 : 0)}</td>
          <td>${l.qty}</td>
          <td>${cur}${formatNum(l.premium, dec)}</td>
          <td>${l.side === "BUY" ? (l.delta >= 0 ? "+" : "") : ""}${l.delta}</td>
        </tr>
      `;
    }).join("");
  }

  requestAnimationFrame(() => drawFnoPayoffChart(sel, null));
}

function renderFnoComparisonTable(data) {
  const tbody = el("fno-compare-tbody");
  if (!tbody || !data || !data.strategies) return;
  const cur = data.spec?.currency || "$";
  if (el("fno-compare-meta")) {
    el("fno-compare-meta").textContent = `${data.spec.root} (${data.spec.exchange}) · Lot ${data.spec.lot_size} × ${data.lots} · Exp ${data.expiry_code} · IV ${data.iv_pct}%`;
  }
  tbody.innerHTML = "";
  data.strategies.forEach((s) => {
    const mp = s.max_profit === "UNLIMITED" ? "UNLIMITED" : `${cur}${formatNum(s.max_profit, 0)}`;
    const ml = s.max_loss === "UNLIMITED" ? "UNLIMITED" : `${cur}${formatNum(s.max_loss, 0)}`;
    const be = (s.breakevens || []).length ? s.breakevens.map((b) => `${cur}${formatNum(b, b < 10 ? 4 : 0)}`).join(" / ") : "Spot";
    const biasCls = s.bias === "BULLISH" ? "up" : s.bias === "BEARISH" ? "down" : "";
    const tr = document.createElement("tr");
    tr.className = s.id === state.fnoSelectedStrategyId ? "active-row" : "";
    tr.innerHTML = `
      <td><strong>${escapeHtml(s.name)}</strong>${s.recommended ? ` <span class="fsc-rec">★ BEST</span>` : ""}</td>
      <td>${escapeHtml(s.category)}</td>
      <td><span class="scanner-dir ${biasCls}">${escapeHtml(s.bias)}</span></td>
      <td class="amber">${cur}${formatNum(s.estimated_margin, 0)}</td>
      <td class="up-text">${mp}</td>
      <td class="down-text">${ml}</td>
      <td>${be}</td>
      <td class="cyan">${Number(s.pop_pct || 0).toFixed(1)}%</td>
      <td class="fno-tbl-actions">
        <button class="action-btn fno-inspect-btn">Payoff</button>
        <button class="cmd-btn fno-quick-exec-btn">Paper</button>
      </td>
    `;
    tr.querySelector(".fno-inspect-btn").addEventListener("click", () => {
      state.fnoSelectedStrategyId = s.id;
      renderFnoPanel(data);
      renderFnoComparisonTable(data);
      el("market-fno-panel")?.scrollIntoView({ behavior: "smooth", block: "center" });
    });
    tr.querySelector(".fno-quick-exec-btn").addEventListener("click", () => executeFnoStrategy(s.id));
    tbody.appendChild(tr);
  });
}

function drawFnoPayoffChart(strat, hoverIdx = null) {
  const canvas = el("fno-payoff-canvas");
  if (!canvas || !strat || !strat.payoff_curve || !strat.payoff_curve.length || !state.fnoData) return;
  const setup = setupHiDpiCanvas(canvas);
  if (!setup) return;
  const { ctx, w, h } = setup;

  const curve = strat.payoff_curve;
  const cur = state.fnoData.spec?.currency || "$";
  const spotNow = Number(state.fnoData.spot || curve[Math.floor(curve.length / 2)].spot);
  const pad = { top: 18, right: 66, bottom: 26, left: 14 };
  const plotW = w - pad.left - pad.right;
  const plotH = h - pad.top - pad.bottom;

  let minY = 0;
  let maxY = 0;
  curve.forEach((p) => {
    minY = Math.min(minY, p.pnl);
    maxY = Math.max(maxY, p.pnl);
  });
  const spanY = Math.max(10, maxY - minY);
  minY -= spanY * 0.14;
  maxY += spanY * 0.14;

  const minS = curve[0].spot;
  const maxS = curve[curve.length - 1].spot;
  const xOfSpot = (s) => pad.left + ((s - minS) / Math.max(1e-6, maxS - minS)) * plotW;
  const yOf = (v) => pad.top + ((maxY - v) / (maxY - minY)) * plotH;
  const yZero = yOf(0);

  ctx.clearRect(0, 0, w, h);

  // Subtle horizontal grid
  ctx.strokeStyle = "#1a2534";
  ctx.lineWidth = 1;
  ctx.font = "10px JetBrains Mono, monospace";
  ctx.fillStyle = "#8b9bb0";
  for (let g = 0; g <= 4; g += 1) {
    const val = minY + ((maxY - minY) * g) / 4;
    const y = yOf(val);
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(w - pad.right, y);
    ctx.stroke();
    const lbl = `${val >= 0 ? "+" : ""}${Math.round(val)}`;
    ctx.fillText(lbl, w - pad.right + 5, y + 3);
  }

  // Zero Breakeven Line
  ctx.strokeStyle = "rgba(216, 178, 92, 0.70)";
  ctx.lineWidth = 1.2;
  ctx.beginPath();
  ctx.moveTo(pad.left, yZero);
  ctx.lineTo(w - pad.right, yZero);
  ctx.stroke();

  // Profit / Loss Shaded Area under curve
  ctx.save();
  ctx.beginPath();
  ctx.rect(pad.left, pad.top, plotW, Math.max(0, yZero - pad.top));
  ctx.clip();
  ctx.fillStyle = "rgba(0, 230, 118, 0.16)";
  ctx.beginPath();
  ctx.moveTo(xOfSpot(curve[0].spot), yZero);
  curve.forEach((p) => ctx.lineTo(xOfSpot(p.spot), yOf(p.pnl)));
  ctx.lineTo(xOfSpot(curve[curve.length - 1].spot), yZero);
  ctx.closePath();
  ctx.fill();
  ctx.restore();

  ctx.save();
  ctx.beginPath();
  ctx.rect(pad.left, yZero, plotW, Math.max(0, h - pad.bottom - yZero));
  ctx.clip();
  ctx.fillStyle = "rgba(255, 77, 109, 0.16)";
  ctx.beginPath();
  ctx.moveTo(xOfSpot(curve[0].spot), yZero);
  curve.forEach((p) => ctx.lineTo(xOfSpot(p.spot), yOf(p.pnl)));
  ctx.lineTo(xOfSpot(curve[curve.length - 1].spot), yZero);
  ctx.closePath();
  ctx.fill();
  ctx.restore();

  // Payoff Curve Line
  ctx.strokeStyle = "#00d2ff";
  ctx.lineWidth = 2.2;
  ctx.beginPath();
  curve.forEach((p, i) => {
    const x = xOfSpot(p.spot);
    const y = yOf(p.pnl);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();

  // Current Spot Vertical Dashed Line
  const sx = xOfSpot(spotNow);
  ctx.strokeStyle = "#ff9f1c";
  ctx.setLineDash([4, 4]);
  ctx.beginPath();
  ctx.moveTo(sx, pad.top);
  ctx.lineTo(sx, h - pad.bottom);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.fillStyle = "#ff9f1c";
  ctx.fillText(`SPOT ${formatNum(spotNow, spotNow < 10 ? 4 : 0)}`, Math.max(pad.left, sx - 32), pad.top - 5);

  // X Axis labels
  ctx.fillStyle = "#8b9bb0";
  [0, Math.floor(curve.length / 2), curve.length - 1].forEach((idx) => {
    const pt = curve[idx];
    ctx.fillText(`${cur}${formatNum(pt.spot, pt.spot < 10 ? 3 : 0)}`, Math.max(pad.left, xOfSpot(pt.spot) - 24), h - 8);
  });

  if (hoverIdx !== null && curve[hoverIdx]) {
    const pt = curve[hoverIdx];
    const hx = xOfSpot(pt.spot);
    const hy = yOf(pt.pnl);
    ctx.strokeStyle = "rgba(255,255,255,0.35)";
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(hx, pad.top);
    ctx.lineTo(hx, h - pad.bottom);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = pt.pnl >= 0 ? "#00e676" : "#ff4d6d";
    ctx.beginPath();
    ctx.arc(hx, hy, 4.5, 0, Math.PI * 2);
    ctx.fill();
    if (el("fno-payoff-hover")) {
      el("fno-payoff-hover").textContent =
        `Spot ${cur}${formatNum(pt.spot, pt.spot < 10 ? 4 : 2)} (${pt.move_pct >= 0 ? "+" : ""}${pt.move_pct}%) → Expiry P&L: ${pt.pnl >= 0 ? "+" : ""}${cur}${formatNum(pt.pnl, 2)}`;
    }
  }
}

async function executeFnoStrategy(stratIdOverride = null) {
  if (!state.fnoData) return;
  const stratId = stratIdOverride || state.fnoSelectedStrategyId || state.fnoData.recommended_strategy_id;
  const broker = stratIdOverride ? "PAPER" : state.fnoBroker;
  const confirmLive = broker !== "PAPER" ? Boolean(el("fno-arm-live")?.checked) : false;

  try {
    const resp = await fetch("/api/fno/execute", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        broker,
        ticker: state.fnoData.ticker,
        market: state.fnoData.market,
        fno_strategy_id: stratId,
        expiry_days: state.fnoExpiryDays,
        lots: state.fnoLots,
        interval: state.interval,
        strategy: state.strategy,
        exchange: state.fnoData.spec.exchange,
        product: "NRML",
        order_type: "MARKET",
        confirm_live: confirmLive,
      }),
    });
    if (resp.status === 401) {
      el("auth-modal").classList.remove("hidden");
      throw new Error("Terminal locked — unlock with APP_PASSWORD first.");
    }
    const res = await resp.json();
    if (!resp.ok) throw new Error(res.detail || "F&O execution failed");
    setBanner(`F&O Trade Executed: ${res.ticket.id} · ${res.ticket.symbol} (${res.ticket.status})`);
    if (el("fno-exec-feedback")) {
      el("fno-exec-feedback").textContent = `✓ ${res.ticket.id} opened: ${res.ticket.symbol} (${res.ticket.status})`;
      el("fno-exec-feedback").className = "fno-exec-feedback up-text";
    }
    showToast(
      `F&O Strategy Executed`,
      `${res.ticket.symbol} (${res.ticket.status})`,
      "success",
      "View Portfolio →",
      () => switchSection("BROKER"),
    );
    await loadExecutions();
    if (broker === "PAPER") await loadPaperPortfolio(false);
  } catch (err) {
    setBanner(`F&O execution error: ${err.message}`, true);
    if (el("fno-exec-feedback")) {
      el("fno-exec-feedback").textContent = `✕ ${err.message}`;
      el("fno-exec-feedback").className = "fno-exec-feedback down-text";
    }
    showToast("F&O Execution Failed", err.message, "error");
  }
}

async function boot() {
  updateClock();
  updateCalcFormulaHint();
  state.chartCountdown = liveRefreshSeconds();
  updateLiveAutoBadges();
  setInterval(() => {
    updateClock();
    tickLiveNews();
    tickLiveAuto();
  }, 1000);
  setInterval(() => {
    if (state.paperPortfolio && state.paperPortfolio.open_positions && state.paperPortfolio.open_positions.length > 0) {
      loadPaperPortfolio(true);
    }
  }, 15_000);
  initEvents();
  attachChartInteractions();
  initEarthGlobe();
  await checkAuthStatus();
  await loadMarkets();
  loadTickerStrip();
  loadSectorNews(false);
  loadGlobalEarth("INDIA", false);
  loadBrokerStatus();
  loadExecutions();
  loadPaperPortfolio(false);
  switchSection("HOME", { skipLoad: true });
}

boot();
