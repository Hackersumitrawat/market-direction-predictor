const state = {
  markets: {},
  activeMarketTab: "ALL",
  watchlistFilter: "",
  selectedTicker: "^NSEI",
  selectedMarket: "INDIA",
  interval: "1d",
  horizon: 1,
  period: "5y",
  strategy: "CONFLUENCE_TREND_MOMENTUM",
  chartSource: "quant",
  tvKey: "",
  broker: "PAPER",
  brokerStatus: null,
  chartBars: 220,
  capital: 100000,
  riskPct: 1.0,
  slippageBps: 4,
  overlays: { ema: true, sma: true, bb: false, vwap: false, signals: true, forecast: true },
  liveAuto: false,
  liveTimer: null,
  newsSector: "ALL",
  newsCountdown: 10,
  sectorNews: null,
  data: null,
  scannerOpen: false,
  scanMarket: "ALL",
  scanDir: "ALL",
  scanSort: "action",
  scanResults: null,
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
      chip.addEventListener("click", () => selectInstrument(it.ticker, it.market));
      wrap.appendChild(chip);
    });
  } catch {
    el("tape-items").innerHTML = `<span class="tape-loading">Ticker pulse offline</span>`;
  }
}

async function selectInstrument(ticker, market = null, refresh = false) {
  state.selectedTicker = ticker.trim().toUpperCase();
  if (market) state.selectedMarket = market;
  renderWatchlist();
  setBanner(`Analyzing ${state.selectedTicker} (${state.interval.toUpperCase()}) with purged walk-forward & live news...`);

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
    setBanner("");
    renderAnalysis(payload);
  } catch (err) {
    setBanner(`Error analyzing ${state.selectedTicker} (${state.interval}): ${err.message}`, true);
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
  renderTradePlan(d.trade_plan, pxPrefix, priceDecimals, d.slippage_bps);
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
  el("bh-ret-pct").textContent = formatSignedPct(bt.buy_hold_cum_ret_pct, 1);
  el("bt-sharpe").textContent = bt.sharpe_ratio.toFixed(2);
  el("bt-pf").textContent = bt.profit_factor.toFixed(2);
  el("bt-dd").textContent = `${bt.max_drawdown_pct.toFixed(1)}%`;
  el("oos-span-label").textContent = `OOS: ${bt.oos_start_date} → ${bt.oos_end_date}`;

  renderFactors(d);
  renderNews(d.news);
  syncExecTicketFromAnalysis(d);
  renderActiveChartView();
  drawEquityChart();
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

function renderTradePlan(tp, pxPrefix, decimals, slippageBps) {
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
  el("lvl-entry").textContent = `${pxPrefix}${formatNum(tp.entry_price, decimals)}`;
  el("lvl-sl").textContent = `${pxPrefix}${formatNum(tp.stop_loss, decimals)} (-${tp.stop_distance_pct}%)`;
  el("lvl-tp1").textContent = `${pxPrefix}${formatNum(tp.take_profit_1, decimals)} (${sign}${tp.target_1_pct}%)`;
  el("lvl-tp2").textContent = `${pxPrefix}${formatNum(tp.take_profit_2, decimals)} (${sign}${tp.target_2_pct}%)`;
  el("lvl-risk-take").textContent = `${tp.risk_per_trade_pct.toFixed(2)}% (1/4 Kelly ${tp.kelly_pct.toFixed(1)}%)`;
  el("lvl-size").textContent = `${tp.recommended_units} units (${pxPrefix}${formatNum(tp.risk_amount, 0)} risk)`;
  el("slippage-badge").textContent = `SLIPPAGE: ${slippageBps} BPS ROUND-TRIP`;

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
  const rect = canvas.parentElement.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.max(300, Math.floor((rect.width - 12) * dpr));
  canvas.height = Math.max(180, Math.floor((rect.height - 12) * dpr));
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { ctx, w: rect.width - 12, h: rect.height - 12 };
}

function drawPriceChart(hoverIdx = null) {
  if (!state.data || !state.data.price_series.length) return;
  const canvas = el("price-canvas");
  const { ctx, w, h } = setupHiDpiCanvas(canvas);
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
  const { ctx, w, h } = setupHiDpiCanvas(canvas);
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
  });
}

function toggleAutoLive() {
  state.liveAuto = !state.liveAuto;
  const btn = el("live-auto-btn");
  btn.classList.toggle("live-active", state.liveAuto);
  el("live-auto-label").textContent = state.liveAuto ? "AUTO LIVE: 30S" : "AUTO LIVE: OFF";

  if (state.liveTimer) {
    clearInterval(state.liveTimer);
    state.liveTimer = null;
  }
  if (state.liveAuto) {
    state.liveTimer = setInterval(() => {
      loadTickerStrip();
      selectInstrument(state.selectedTicker, state.selectedMarket, true);
      if (state.scannerOpen) runMarketScan(true);
    }, 30_000);
  }
}

function initEvents() {
  el("live-auto-btn").addEventListener("click", toggleAutoLive);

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
      selectInstrument(state.selectedTicker, state.selectedMarket);
      if (state.scannerOpen) runMarketScan(false);
    });
  });

  document.querySelectorAll("[data-horizon]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-horizon]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.horizon = Number(btn.dataset.horizon);
      selectInstrument(state.selectedTicker, state.selectedMarket);
      if (state.scannerOpen) runMarketScan(false);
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
    if (cap > 0) state.capital = cap;
    if (rsk >= 0.25 && rsk <= 5.0) state.riskPct = rsk;
    if (slip >= 0) state.slippageBps = slip;
    selectInstrument(state.selectedTicker, state.selectedMarket);
  });

  el("strategy-select").addEventListener("change", (e) => {
    state.strategy = e.target.value;
    selectInstrument(state.selectedTicker, state.selectedMarket);
  });

  document.querySelectorAll("[data-period]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-period]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.period = btn.dataset.period;
      selectInstrument(state.selectedTicker, state.selectedMarket);
      if (state.scannerOpen) runMarketScan(false);
    });
  });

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
  el("load-nfo-btn").addEventListener("click", loadZerodhaNfoContracts);
  el("execute-order-btn").addEventListener("click", submitQuantOrder);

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
    selectInstrument(val, null);
    el("ticker-input").value = "";
  });

  el("refresh-btn").addEventListener("click", () => {
    loadTickerStrip();
    selectInstrument(state.selectedTicker, state.selectedMarket, true);
  });

  el("toggle-scanner-btn").addEventListener("click", () => {
    state.scannerOpen = !state.scannerOpen;
    el("scanner-panel").classList.toggle("hidden", !state.scannerOpen);
    el("toggle-scanner-btn").classList.toggle("active", state.scannerOpen);
    if (state.scannerOpen && !state.scanResults) {
      runMarketScan(false);
    }
  });

  el("close-scanner-btn").addEventListener("click", () => {
    state.scannerOpen = false;
    el("scanner-panel").classList.add("hidden");
    el("toggle-scanner-btn").classList.remove("active");
  });

  el("scan-market-group").addEventListener("click", (e) => {
    if (!e.target.matches("[data-scan-market]")) return;
    el("scan-market-group").querySelectorAll("[data-scan-market]").forEach((b) => b.classList.remove("active"));
    e.target.classList.add("active");
    state.scanMarket = e.target.dataset.scanMarket;
    runMarketScan(false);
  });

  el("scan-dir-group").addEventListener("click", (e) => {
    if (!e.target.matches("[data-scan-dir]")) return;
    el("scan-dir-group").querySelectorAll("[data-scan-dir]").forEach((b) => b.classList.remove("active"));
    e.target.classList.add("active");
    state.scanDir = e.target.dataset.scanDir;
    renderScannerTable();
  });

  el("scan-sort-select").addEventListener("change", (e) => {
    state.scanSort = e.target.value;
    renderScannerTable();
  });

  el("run-scan-btn").addEventListener("click", () => {
    runMarketScan(true);
  });
}

async function runMarketScan(refresh = false) {
  const btn = el("run-scan-btn");
  const tbody = el("scanner-tbody");
  btn.disabled = true;
  btn.textContent = "SCANNING...";
  el("scanner-meta").textContent = `Scanning ${state.scanMarket} (${state.interval.toUpperCase()} / ${state.horizon} bar)...`;
  tbody.innerHTML = `<tr><td colspan="8" class="scanner-empty">Running purged walk-forward scan across ${escapeHtml(state.scanMarket)}...</td></tr>`;

  try {
    const params = new URLSearchParams({
      market: state.scanMarket,
      horizon: String(state.horizon),
      interval: state.interval,
      period: state.period,
      slippage_bps: String(state.slippageBps),
      refresh: refresh ? "true" : "false",
    });
    const resp = await fetch(`/api/scan?${params.toString()}`);
    const payload = await resp.json();
    if (!resp.ok) {
      throw new Error(payload.detail || "Scan failed");
    }
    state.scanResults = payload;
    el("scanner-meta").textContent =
      `${payload.count} instruments · ${payload.interval.toUpperCase()} · ${payload.scanned_at}`;
    renderScannerTable();
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="8" class="scanner-empty down-text">Scan error: ${escapeHtml(err.message)}</td></tr>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "RUN SCAN";
  }
}

function renderScannerTable() {
  const tbody = el("scanner-tbody");
  const payload = state.scanResults;
  if (!payload || !payload.items) return;

  let rows = [...payload.items];
  if (state.scanDir === "TAKE") {
    rows = rows.filter((r) => !r.trade_decision.startsWith("NO TRADE"));
  } else if (state.scanDir !== "ALL") {
    rows = rows.filter((r) => r.direction === state.scanDir);
  }

  rows.sort((a, b) => {
    if (state.scanSort === "oos") return b.oos_win_pct - a.oos_win_pct;
    if (state.scanSort === "move") return Math.abs(b.expected_move_pct) - Math.abs(a.expected_move_pct);
    if (state.scanSort === "conf") return b.predicted_win_pct - a.predicted_win_pct;
    const aAct = a.trade_decision.startsWith("NO TRADE") ? 0 : 1;
    const bAct = b.trade_decision.startsWith("NO TRADE") ? 0 : 1;
    if (bAct !== aAct) return bAct - aAct;
    return b.predicted_win_pct - a.predicted_win_pct;
  });

  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="8" class="scanner-empty">No instruments match this filter.</td></tr>`;
    return;
  }

  tbody.innerHTML = "";
  rows.forEach((r) => {
    const pxPrefix = currencyPrefix(r.market, r.ticker);
    const decimals = r.last_close < 10 ? 4 : 2;
    const decCls = r.trade_decision === "TAKE BUY" ? "up" : r.trade_decision === "TAKE SELL SHORT" ? "down" : "";
    const newsCls = r.news_condition === "BULLISH" ? "up-text" : r.news_condition === "BEARISH" ? "down-text" : "amber";

    const tr = document.createElement("tr");
    tr.className = `scanner-row ${r.ticker === state.selectedTicker ? "active-row" : ""}`;
    tr.innerHTML = `
      <td>
        <span class="scanner-sym">${escapeHtml(r.ticker)}</span>
        <span class="scanner-name">${escapeHtml(r.name)}</span>
      </td>
      <td>${escapeHtml(r.market)}</td>
      <td>${pxPrefix}${formatNum(r.last_close, decimals)}</td>
      <td><span class="scanner-dir ${decCls}">${escapeHtml(r.trade_decision)} (${escapeHtml(r.trade_score)})</span></td>
      <td class="amber">${r.predicted_win_pct.toFixed(1)}%</td>
      <td class="cyan">${r.oos_win_pct.toFixed(1)}%</td>
      <td>${pxPrefix}${formatNum(r.entry_price, decimals)} / ${pxPrefix}${formatNum(r.stop_loss, decimals)} / ${pxPrefix}${formatNum(r.take_profit_1, decimals)}</td>
      <td class="${newsCls}">${escapeHtml(r.news_condition)}</td>
    `;
    tr.addEventListener("click", () => {
      selectInstrument(r.ticker, r.market);
      renderScannerTable();
      el("asset-header").scrollIntoView({ behavior: "smooth", block: "start" });
    });
    tbody.appendChild(tr);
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
    state.newsCountdown = 10;
    loadSectorNews(true);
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
    const res = await resp.json();
    if (!resp.ok) throw new Error(res.detail || "Order failed");
    setBanner(`Order ${res.ticket.id} (${res.ticket.broker} ${res.ticket.side} ${res.ticket.symbol}) -> ${res.ticket.status}`);
    await loadExecutions();
  } catch (err) {
    setBanner(`Execution error: ${err.message}`, true);
  }
}

async function boot() {
  updateClock();
  setInterval(() => {
    updateClock();
    tickLiveNews();
  }, 1000);
  initEvents();
  attachChartInteractions();
  await loadMarkets();
  loadTickerStrip();
  loadSectorNews(false);
  loadBrokerStatus();
  loadExecutions();
  await selectInstrument("^NSEI", "INDIA");
}

boot();
