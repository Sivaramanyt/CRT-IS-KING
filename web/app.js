const STORAGE_KEY = "crt_api_base";
let API_BASE = (localStorage.getItem(STORAGE_KEY) || window.CRT_API_BASE || "").replace(/\/+$/, "");

let DATA = {
  last_scan_ist: "Not connected",
  summary: { total_trades: 0, today_trades: 0, wins: 0, losses: 0, breakeven: 0, open: 0, win_rate: 0, net_r: 0 },
  per_coin: [],
  watchlist: {},
  recent_trades: []
};

let activeCoin = "BTCUSD";
let sigFilter = "ALL";
let histFilter = "ALL";
let hoverIdx = -1;

function fmtPrice(p) {
  const n = Number(p || 0);
  if (n >= 1000) return n.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 2 });
  if (n >= 1) return n.toFixed(3);
  if (n >= 0.1) return n.toFixed(4);
  return n.toFixed(5);
}

function fmtIST(unixSec) {
  return new Date(unixSec * 1000).toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: true
  }) + " IST";
}

function switchTab(tab) {
  document.querySelectorAll(".tab-btn").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".panel").forEach(p => p.classList.toggle("active", p.id === "panel-" + tab));
  if (tab === "portfolio") setTimeout(drawEquity, 30);
  if (tab === "chart") setTimeout(drawCandles, 30);
}
document.querySelectorAll(".tab-btn").forEach(b => b.addEventListener("click", () => switchTab(b.dataset.tab)));

function renderAll() {
  const s = DATA.summary;
  const netEl = document.getElementById("kpi-net-r");
  netEl.textContent = (s.net_r >= 0 ? "+" : "") + s.net_r.toFixed(2) + "R";
  netEl.className = "hero-val mono " + (s.net_r >= 0 ? "pos" : "neg");
  const usd = s.net_r * 20;
  document.getElementById("kpi-sub").textContent = `At $20 risk/trade = ${usd >= 0 ? "+" : "-"}$${Math.abs(usd).toFixed(2)}`;
  document.getElementById("kpi-open-badge").textContent = `${s.open} Open`;
  document.getElementById("kpi-total").textContent = s.total_trades;
  document.getElementById("kpi-today").textContent = `${s.today_trades} today`;
  document.getElementById("kpi-wins").textContent = s.wins;
  document.getElementById("kpi-wr").textContent = `${s.win_rate.toFixed(1)}% excl. BE`;
  document.getElementById("kpi-losses").textContent = s.losses;
  document.getElementById("kpi-be").textContent = s.breakeven;
  document.getElementById("last-scan-label").textContent = DATA.last_scan_ist;

  const closed = s.wins + s.losses + s.breakeven;
  const pw = closed ? (s.wins / closed) * 100 : 0;
  const pb = closed ? (s.breakeven / closed) * 100 : 0;
  const pl = closed ? (s.losses / closed) * 100 : 0;
  document.getElementById("bar-win").style.width = pw + "%";
  document.getElementById("bar-be").style.width = pb + "%";
  document.getElementById("bar-loss").style.width = pl + "%";
  document.getElementById("lbl-win").textContent = `Win ${s.wins} (${pw.toFixed(1)}%)`;
  document.getElementById("lbl-be").textContent = `BE ${s.breakeven} (${pb.toFixed(1)}%)`;
  document.getElementById("lbl-loss").textContent = `Loss ${s.losses} (${pl.toFixed(1)}%)`;
  document.getElementById("kpi-winbe").textContent = `${(pw + pb).toFixed(1)}% Win + BE`;

  renderCoinPerf();
  renderWatchlist();
  renderCoinPills();
  updateChartMeta();
  renderHistory();
  drawEquity();
}

function renderCoinPerf() {
  const el = document.getElementById("coin-perf-list");
  if (!DATA.per_coin.length) {
    el.innerHTML = `<p style="font-size:12px;color:var(--muted);margin:0">No data loaded yet.</p>`;
    return;
  }
  const maxAbs = Math.max(...DATA.per_coin.map(c => Math.abs(c.net_r)), 1);
  el.innerHTML = DATA.per_coin.map(c => {
    const pos = c.net_r >= 0;
    const w = Math.max(8, (Math.abs(c.net_r) / maxAbs) * 100);
    return `
      <button class="coin-row" onclick="openCoin('${c.symbol}')">
        <div style="width:110px;flex-shrink:0">
          <div class="mono" style="font-size:13px;font-weight:700">${c.symbol}</div>
          <div class="mono" style="font-size:11px;color:var(--muted)">${c.wins}W · ${c.losses}L · ${c.be}BE</div>
        </div>
        <div class="bar-track"><div class="bar-fill" style="width:${w}%;background:${pos ? 'var(--green)' : 'var(--red)'}"></div></div>
        <div class="mono ${pos ? 'pos' : 'neg'}" style="width:68px;text-align:right;font-size:13px;font-weight:700">${pos ? '+' : ''}${c.net_r.toFixed(2)}R</div>
      </button>`;
  }).join("");
}

function renderWatchlist() {
  const grid = document.getElementById("scanner-grid");
  const list = Object.values(DATA.watchlist || {}).filter(d => sigFilter === "ALL" || (d.setup && d.setup.signal === sigFilter));
  if (!list.length) {
    grid.innerHTML = `<div class="card" style="color:var(--muted);font-size:13px">No matching coins yet. Connect your Koyeb URL in the Connect tab.</div>`;
    return;
  }
  grid.innerHTML = list.map(d => {
    const s = d.setup || {};
    const isBuy = s.signal === "BUY";
    const chgPos = d.chg24 >= 0;
    return `
      <div class="card" style="margin:0;cursor:pointer" onclick="openCoin('${d.symbol}')">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;margin-bottom:10px">
          <div>
            <span class="mono" style="font-size:15px;font-weight:700">${d.symbol}</span>
            ${s.signal ? `<span class="badge ${isBuy ? 'badge-buy' : 'badge-sell'}" style="margin-left:6px">${s.signal}</span>` : ""}
            <div style="font-size:12px;color:var(--muted);margin-top:2px">${s.model || "Scanning"} · SMT: ${s.smt_vs_btc || "-"}</div>
          </div>
          <div style="text-align:right" class="mono">
            <div style="font-size:15px;font-weight:700">${fmtPrice(d.price)}</div>
            <div class="${chgPos ? 'pos' : 'neg'}" style="font-size:12px;font-weight:600">${chgPos ? '+' : ''}${d.chg24.toFixed(2)}%</div>
          </div>
        </div>
        ${s.crt_high ? `
        <div class="level-grid mono" style="grid-template-columns:repeat(3,1fr)">
          <div class="level-box"><div class="lbl">High</div><div class="val">${fmtPrice(s.crt_high)}</div></div>
          <div class="level-box"><div class="lbl">50% TP1</div><div class="val info">${fmtPrice(s.crt_mid)}</div></div>
          <div class="level-box"><div class="lbl">Low</div><div class="val">${fmtPrice(s.crt_low)}</div></div>
        </div>` : ""}
      </div>`;
  }).join("");
}

document.querySelectorAll("#sig-pills .pill").forEach(b => b.addEventListener("click", () => {
  sigFilter = b.dataset.filter;
  document.querySelectorAll("#sig-pills .pill").forEach(x => x.classList.toggle("active", x === b));
  renderWatchlist();
}));

function renderCoinPills() {
  const syms = Object.keys(DATA.watchlist || {});
  if (syms.length && !DATA.watchlist[activeCoin]) activeCoin = syms[0];
  document.getElementById("chart-coin-pills").innerHTML = syms.map(sym =>
    `<button class="pill mono ${sym === activeCoin ? 'active' : ''}" onclick="openCoin('${sym}')">${sym.replace('USD','')}</button>`
  ).join("");
}

function openCoin(sym) {
  activeCoin = sym; hoverIdx = -1;
  renderCoinPills(); switchTab("chart"); updateChartMeta();
}

function updateChartMeta() {
  const d = DATA.watchlist[activeCoin];
  if (!d || !d.setup) return;
  const s = d.setup;
  document.getElementById("chart-symbol").textContent = `${d.symbol} · 4H`;
  const badge = document.getElementById("chart-badge");
  badge.textContent = s.signal;
  badge.className = "badge " + (s.signal === "BUY" ? "badge-buy" : "badge-sell");
  document.getElementById("lvl-high").textContent = fmtPrice(s.crt_high);
  document.getElementById("lvl-mid").textContent = fmtPrice(s.crt_mid);
  document.getElementById("lvl-low").textContent = fmtPrice(s.crt_low);
  document.getElementById("lvl-sweep").textContent = fmtPrice(s.sweep_extreme);
}

function drawEquity() {
  const canvas = document.getElementById("equityCanvas");
  if (!canvas) return;
  const dpr = window.devicePixelRatio || 1;
  const w = Math.max(260, canvas.parentElement.clientWidth - 16);
  const h = 180;
  canvas.width = w * dpr; canvas.height = h * dpr; canvas.style.height = h + "px";
  const ctx = canvas.getContext("2d"); ctx.scale(dpr, dpr); ctx.clearRect(0, 0, w, h);

  const trades = [...(DATA.recent_trades || [])].reverse();
  const vals = [0]; let acc = 0;
  trades.forEach(t => { acc = +(acc + t.r_multiple).toFixed(2); vals.push(acc); });
  if (vals.length < 2) return;

  const minV = Math.min(...vals, -1), maxV = Math.max(...vals, 1);
  const padL = 46, padR = 12, padT = 14, padB = 18;
  const xAt = i => padL + (i / (vals.length - 1)) * (w - padL - padR);
  const yAt = v => padT + (1 - (v - minV) / (maxV - minV || 1)) * (h - padT - padB);

  ctx.strokeStyle = "#243040"; ctx.fillStyle = "#8b99a8"; ctx.font = "11px monospace"; ctx.textAlign = "right"; ctx.textBaseline = "middle";
  for (let g = 0; g <= 3; g++) {
    const gv = minV + ((maxV - minV) * g) / 3, gy = yAt(gv);
    ctx.beginPath(); ctx.moveTo(padL, gy); ctx.lineTo(w - padR, gy); ctx.stroke();
    ctx.fillText((gv >= 0 ? "+" : "") + gv.toFixed(1) + "R", padL - 6, gy);
  }
  ctx.beginPath();
  vals.forEach((v, i) => (i === 0 ? ctx.moveTo(xAt(i), yAt(v)) : ctx.lineTo(xAt(i), yAt(v))));
  ctx.strokeStyle = vals[vals.length - 1] >= 0 ? "#10b981" : "#ef4444";
  ctx.lineWidth = 2.2; ctx.lineJoin = "round"; ctx.stroke();
}

function drawCandles() {
  const d = DATA.watchlist[activeCoin];
  const canvas = document.getElementById("candleCanvas");
  if (!d || !d.candles || !canvas) return;
  const candles = d.candles, s = d.setup, showSL = document.getElementById("toggle-sl").checked;

  const dpr = window.devicePixelRatio || 1;
  const w = Math.max(260, canvas.parentElement.clientWidth - 16);
  const h = 260;
  canvas.width = w * dpr; canvas.height = h * dpr; canvas.style.height = h + "px";
  const ctx = canvas.getContext("2d"); ctx.scale(dpr, dpr); ctx.clearRect(0, 0, w, h);

  let minP = Infinity, maxP = -Infinity;
  candles.forEach(k => { minP = Math.min(minP, k[3]); maxP = Math.max(maxP, k[2]); });
  const pad = (maxP - minP) * 0.1 || 1; minP -= pad; maxP += pad;
  const padL = 6, padR = 64, padT = 16, padB = 20;
  const cw = w - padL - padR, ch = h - padT - padB;
  const step = cw / candles.length, bw = Math.max(4, step * 0.58);
  const xC = i => padL + i * step + step / 2;
  const yAt = p => padT + (1 - (p - minP) / (maxP - minP)) * ch;

  ctx.strokeStyle = "#243040"; ctx.fillStyle = "#8b99a8"; ctx.font = "11px monospace"; ctx.textAlign = "left"; ctx.textBaseline = "middle";
  for (let g = 0; g <= 4; g++) {
    const gp = minP + ((maxP - minP) * g) / 4, gy = yAt(gp);
    ctx.beginPath(); ctx.moveTo(padL, gy); ctx.lineTo(w - padR, gy); ctx.stroke();
    ctx.fillText(fmtPrice(gp), w - padR + 5, gy);
  }

  if (s) {
    const x0 = xC(s.crt_idx_local) - step / 2;
    ctx.fillStyle = "rgba(59,130,246,0.09)";
    ctx.fillRect(x0, yAt(s.crt_high), w - padR - x0, yAt(s.crt_low) - yAt(s.crt_high));
    const lvl = (p, c, dash, t) => {
      const y = yAt(p);
      ctx.save(); ctx.strokeStyle = c; if (dash) ctx.setLineDash([4, 3]);
      ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(w - padR, y); ctx.stroke(); ctx.restore();
      ctx.fillStyle = c; ctx.fillText(t, x0 + 4, y - 7);
    };
    lvl(s.crt_high, "#e6edf3", false, "H");
    lvl(s.crt_mid, "#3b82f6", true, "50%");
    lvl(s.crt_low, "#e6edf3", false, "L");
    if (showSL) lvl(s.sweep_extreme, "#ef4444", true, "SL");
  }

  candles.forEach((k, i) => {
    const [, o, hi, lo, cl] = k;
    const cx = xC(i), col = cl >= o ? "#10b981" : "#ef4444";
    ctx.strokeStyle = col; ctx.lineWidth = i === hoverIdx ? 2 : 1.3;
    ctx.beginPath(); ctx.moveTo(cx, yAt(hi)); ctx.lineTo(cx, yAt(lo)); ctx.stroke();
    ctx.fillStyle = col; ctx.fillRect(cx - bw / 2, Math.min(yAt(o), yAt(cl)), bw, Math.max(2, Math.abs(yAt(o) - yAt(cl))));
  });
  canvas._geo = { padL, step, count: candles.length };
}

document.getElementById("candleCanvas").addEventListener("mousemove", ev => {
  const c = ev.currentTarget; if (!c._geo || !DATA.watchlist[activeCoin]) return;
  const x = ev.clientX - c.getBoundingClientRect().left;
  const idx = Math.floor((x - c._geo.padL) / c._geo.step);
  if (idx >= 0 && idx < c._geo.count) {
    hoverIdx = idx; drawCandles();
    const k = DATA.watchlist[activeCoin].candles[idx];
    document.getElementById("candle-tooltip").textContent =
      `${fmtIST(k[0])}  ·  O ${fmtPrice(k[1])}  H ${fmtPrice(k[2])}  L ${fmtPrice(k[3])}  C ${fmtPrice(k[4])}`;
  }
});
document.getElementById("toggle-sl").addEventListener("change", drawCandles);

function renderHistory() {
  const list = document.getElementById("history-list");
  const items = (DATA.recent_trades || []).filter(t => histFilter === "ALL" || t.outcome === histFilter);
  if (!items.length) {
    list.innerHTML = `<div class="card" style="color:var(--muted);font-size:13px">No trades match this filter yet.</div>`;
    return;
  }
  list.innerHTML = items.map(t => {
    const bc = t.outcome === "WIN" ? "badge-win" : t.outcome === "LOSS" ? "badge-loss" : t.outcome === "BE" ? "badge-be" : "badge-open";
    const rc = t.r_multiple > 0 ? "pos" : t.r_multiple < 0 ? "neg" : "";
    return `
      <details class="trade">
        <summary>
          <div>
            <span class="mono" style="font-weight:700">${t.symbol}</span>
            <span class="${t.direction === 'BUY' ? 'pos' : 'neg'}" style="font-size:12px;font-weight:700;margin:0 4px">${t.direction}</span>
            <span class="badge ${bc}">${t.outcome}</span>
            <div class="mono" style="font-size:11px;color:var(--muted);margin-top:2px">${t.entry_ist} · ${t.model}</div>
          </div>
          <div class="mono" style="text-align:right">
            <div class="${rc}" style="font-weight:700">${t.r_multiple > 0 ? '+' : ''}${t.r_multiple.toFixed(2)}R</div>
            <div style="font-size:11px;color:var(--muted)">${t.key_level} · ${t.tbs_gap}c</div>
          </div>
        </summary>
        <div class="trade-body mono">
          <div><div style="color:var(--muted)">Entry</div><strong>${fmtPrice(t.entry)}</strong></div>
          <div><div style="color:var(--muted)">SL</div><strong class="neg">${fmtPrice(t.sl)}</strong></div>
          <div><div style="color:var(--muted)">TP1 (50%)</div><strong class="info">${fmtPrice(t.tp1)}</strong></div>
          <div><div style="color:var(--muted)">TP2 (2R)</div><strong class="pos">${fmtPrice(t.tp2)}</strong></div>
          <div><div style="color:var(--muted)">SMT vs BTC</div><strong>${t.smt_vs_btc}</strong></div>
        </div>
      </details>`;
  }).join("");
}

document.querySelectorAll("#hist-pills .pill").forEach(b => b.addEventListener("click", () => {
  histFilter = b.dataset.status;
  document.querySelectorAll("#hist-pills .pill").forEach(x => x.classList.toggle("active", x === b));
  renderHistory();
}));

async function fetchLive() {
  const chip = document.getElementById("status-chip");
  const lbl = document.getElementById("data-source-label");
  if (!API_BASE) {
    chip.textContent = "Connect Koyeb";
    return;
  }
  try {
    const res = await fetch(`${API_BASE}/api/portfolio`, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    DATA = await res.json();
    chip.textContent = "● Live";
    chip.classList.add("live");
    lbl.innerHTML = `<strong>Live Delta Exchange India</strong> · Auto-refreshes every 60s`;
    renderAll();
  } catch (err) {
    chip.textContent = "Waking up…";
    chip.classList.remove("live");
    lbl.innerHTML = `<strong>Could not reach Koyeb yet:</strong> ${err.message}`;
  }
}

document.getElementById("api-input").value = API_BASE;
document.getElementById("save-api-btn").addEventListener("click", () => {
  API_BASE = document.getElementById("api-input").value.trim().replace(/\/+$/, "");
  localStorage.setItem(STORAGE_KEY, API_BASE);
  document.getElementById("connect-msg").textContent = "Saved! Fetching live data…";
  fetchLive();
  switchTab("portfolio");
});

renderAll();
fetchLive();
setInterval(fetchLive, 60000);
window.addEventListener("resize", () => { drawEquity(); drawCandles(); });
