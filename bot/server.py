"""24/7 Koyeb Web Service: live CRT+TBS scanner, Telegram alerts, and JSON API for Vercel."""

from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
import time
import traceback

from strategy import SYMBOLS
from strategy.chart import render_setup_chart_png
from strategy.crt import scan_crt_setups
from strategy.delta_api import fetch_candles
from strategy.entry_15m import find_15m_entry, simulate_trade
from strategy.telegram_bot import (
    format_entry_alert,
    format_outcome_alert,
    is_configured as tg_is_configured,
    send_message,
    send_photo,
)

IST = timezone(timedelta(hours=5, minutes=30))
SCAN_INTERVAL = int(os.environ.get("SCAN_INTERVAL_SECONDS", "300"))
LOOKBACK_DAYS = int(os.environ.get("LOOKBACK_DAYS", "30"))
STARTUP_PING = os.environ.get("TELEGRAM_STARTUP_PING", "1") == "1"
PORT = int(os.environ.get("PORT", "8000"))

_LOCK = threading.Lock()
_STATE: dict = {
    "status": "starting",
    "symbols": SYMBOLS,
    "last_scan_utc": None,
    "last_scan_ist": "Warming up...",
    "last_error": None,
    "scan_count": 0,
    "telegram_configured": False,
    "summary": {
        "total_trades": 0,
        "today_trades": 0,
        "wins": 0,
        "losses": 0,
        "breakeven": 0,
        "open": 0,
        "win_rate": 0.0,
        "net_r": 0.0,
        "raw_4h_total": 0,
        "filtered_4h_total": 0,
    },
    "per_coin": [],
    "watchlist": {},
    "recent_trades": [],
}

# In-memory deduplication sets (seeded silently on first scan so no old spam hits Telegram!)
_SEEN_ENTRIES: set[str] = set()
_SEEN_OUTCOMES: dict[str, str] = {}
_FIRST_SCAN_DONE = False


def _now_ist_str() -> str:
    return datetime.now(IST).strftime("%d %b %Y · %I:%M %p IST")


def _trade_key(symbol: str, direction: str, entry_time: int) -> str:
    return f"{symbol}:{direction}:{entry_time}"


def _is_today_ist(unix_sec: int) -> bool:
    today_ist = datetime.now(IST).date()
    return datetime.fromtimestamp(unix_sec, tz=IST).date() == today_ist


def run_once():
    """Run one complete scan across all 5 watchlist coins and update live state."""
    global _FIRST_SCAN_DONE

    btc_4h = fetch_candles("BTCUSD", resolution="4h", days=LOOKBACK_DAYS + 10)
    raw_4h_total = 0
    filtered_4h_total = 0
    per_coin = []
    all_results = []
    watchlist_snap = {}
    new_alerts = []
    outcome_alerts = []

    for sym in SYMBOLS:
        c4h = btc_4h if sym == "BTCUSD" else fetch_candles(sym, resolution="4h", days=LOOKBACK_DAYS + 10)
        c15m = fetch_candles(sym, resolution="15m", days=LOOKBACK_DAYS + 3)

        raw_setups = scan_crt_setups(
            sym, c4h, btc_candles_4h=btc_4h, require_larger_than_avg=False, require_key_level=True
        )
        filt_setups = scan_crt_setups(
            sym, c4h, btc_candles_4h=btc_4h, require_larger_than_avg=True, require_key_level=True
        )
        raw_4h_total += len(raw_setups)
        filtered_4h_total += len(filt_setups)

        # Latest 4H candle snapshot for Vercel Live Watchlist + Chart tab
        last_4h = c4h[-1] if c4h else None
        p24 = c4h[-7].close if len(c4h) >= 7 else (c4h[0].close if c4h else 0.0)
        chg24 = round((last_4h.close - p24) / p24 * 100.0, 2) if (last_4h and p24) else 0.0
        chart_slice = c4h[-26:]
        offset = len(c4h) - len(chart_slice)

        latest_setup = filt_setups[-1] if filt_setups else (raw_setups[-1] if raw_setups else None)
        setup_obj = None
        if latest_setup:
            crt_local = latest_setup.crt_idx - offset
            sweep_local = latest_setup.manip_end_idx - offset
            setup_obj = {
                "signal": latest_setup.direction,
                "model": latest_setup.model,
                "crt_high": latest_setup.crt_high,
                "crt_low": latest_setup.crt_low,
                "crt_mid": round(latest_setup.crt_mid, 7),
                "sweep_extreme": latest_setup.sweep_extreme,
                "body_pct": round(latest_setup.crt_candle.body_pct, 1),
                "crt_dt": latest_setup.crt_candle.dt_utc(),
                "sweep_dt": latest_setup.manip_candle.dt_utc(),
                "crt_idx_local": max(0, crt_local),
                "sweep_idx_local": max(0, min(len(chart_slice) - 1, sweep_local)),
                "key_level": latest_setup.key_level.kind if latest_setup.key_level else None,
                "smt_vs_btc": latest_setup.smt_vs_btc,
            }

        watchlist_snap[sym] = {
            "symbol": sym,
            "price": last_4h.close if last_4h else 0.0,
            "chg24": chg24,
            "count_30d": len(filt_setups),
            "setup": setup_obj,
            "candles": [[k.time, k.open, k.high, k.low, k.close] for k in chart_slice],
        }

        coin_trades = []
        for s in filt_setups:
            plan = find_15m_entry(s, c15m)
            if plan is None:
                continue
            res = simulate_trade(plan, c15m)
            coin_trades.append(res)
            all_results.append(res)

            tkey = _trade_key(s.symbol, s.direction, plan.entry_candle.time)
            if _FIRST_SCAN_DONE:
                if tkey not in _SEEN_ENTRIES:
                    _SEEN_ENTRIES.add(tkey)
                    new_alerts.append((plan, c4h))
                    _SEEN_OUTCOMES[tkey] = res.outcome
                elif res.outcome != "OPEN" and _SEEN_OUTCOMES.get(tkey) != res.outcome:
                    _SEEN_OUTCOMES[tkey] = res.outcome
                    outcome_alerts.append(res)
            else:
                # First boot: mark history seen silently (no Telegram spam!)
                _SEEN_ENTRIES.add(tkey)
                _SEEN_OUTCOMES[tkey] = res.outcome

        w = sum(1 for r in coin_trades if r.outcome == "WIN")
        l = sum(1 for r in coin_trades if r.outcome == "LOSS")
        be = sum(1 for r in coin_trades if r.outcome == "BE")
        op = sum(1 for r in coin_trades if r.outcome == "OPEN")
        per_coin.append(
            {
                "symbol": sym,
                "raw_4h": len(raw_setups),
                "filtered_4h": len(filt_setups),
                "entries": len(coin_trades),
                "wins": w,
                "losses": l,
                "be": be,
                "open": op,
                "net_r": round(sum(r.r_multiple for r in coin_trades), 2),
            }
        )

    all_results.sort(key=lambda r: r.plan.entry_candle.time, reverse=True)
    wins = sum(1 for r in all_results if r.outcome == "WIN")
    losses = sum(1 for r in all_results if r.outcome == "LOSS")
    bes = sum(1 for r in all_results if r.outcome == "BE")
    opens = sum(1 for r in all_results if r.outcome == "OPEN")
    today_trades = sum(1 for r in all_results if _is_today_ist(r.plan.entry_candle.time))
    decided = wins + losses
    win_rate = round((wins / decided * 100.0), 1) if decided else 0.0
    net_r = round(sum(r.r_multiple for r in all_results), 2)

    recent_trades = [
        {
            "symbol": r.plan.setup.symbol,
            "direction": r.plan.setup.direction,
            "model": r.plan.setup.model,
            "outcome": r.outcome,
            "r_multiple": r.r_multiple,
            "crt_ist": r.plan.setup.crt_candle.dt_ist(),
            "entry_ist": r.plan.entry_candle.dt_ist(),
            "entry_time": r.plan.entry_candle.time,
            "entry": r.plan.entry_price,
            "sl": r.plan.sl_price,
            "tp1": r.plan.tp1_price,
            "tp2": r.plan.tp2_price,
            "key_level": r.plan.setup.key_level.kind if r.plan.setup.key_level else "None",
            "smt_vs_btc": r.plan.setup.smt_vs_btc,
            "tbs_gap": r.plan.gap_candles,
        }
        for r in all_results[:50]
    ]

    with _LOCK:
        _STATE["status"] = "ok"
        _STATE["last_scan_utc"] = datetime.now(timezone.utc).isoformat()
        _STATE["last_scan_ist"] = _now_ist_str()
        _STATE["last_error"] = None
        _STATE["scan_count"] += 1
        _STATE["telegram_configured"] = tg_is_configured()
        _STATE["summary"] = {
            "total_trades": len(all_results),
            "today_trades": today_trades,
            "wins": wins,
            "losses": losses,
            "breakeven": bes,
            "open": opens,
            "win_rate": win_rate,
            "net_r": net_r,
            "raw_4h_total": raw_4h_total,
            "filtered_4h_total": filtered_4h_total,
        }
        _STATE["per_coin"] = sorted(per_coin, key=lambda x: x["net_r"], reverse=True)
        _STATE["watchlist"] = watchlist_snap
        _STATE["recent_trades"] = recent_trades

    # Send Telegram alerts for newly detected live entries / outcomes
    if tg_is_configured():
        for plan, c4h in new_alerts:
            caption = format_entry_alert(plan)
            try:
                png = render_setup_chart_png(plan, c4h)
                send_photo(png, caption, filename=f"{plan.setup.symbol}_{plan.setup.direction}.png")
            except Exception:
                send_message(caption)
        for res in outcome_alerts:
            try:
                send_message(format_outcome_alert(res))
            except Exception as e:
                print(f"[telegram] outcome send failed: {e}", flush=True)

    _FIRST_SCAN_DONE = True
    print(
        f"[scan #{_STATE['scan_count']}] {len(all_results)} trades | "
        f"W:{wins} L:{losses} BE:{bes} O:{opens} | NetR={net_r:+.2f}R | new_alerts={len(new_alerts)}",
        flush=True,
    )


def _background_loop():
    if STARTUP_PING and tg_is_configured():
        try:
            send_message(
                "<b>CRT IS KING Bot is LIVE</b>\n"
                f"Coins: {', '.join(SYMBOLS)}\n"
                "Timeframe: 4H CRT → 15m TBS\n"
                f"Scan interval: every {SCAN_INTERVAL // 60} min"
            )
        except Exception as e:
            print(f"[telegram] startup ping failed: {e}", flush=True)

    while True:
        try:
            run_once()
        except Exception as e:
            with _LOCK:
                _STATE["last_error"] = str(e)
            print(f"[scan error] {e}\n{traceback.format_exc()}", flush=True)
        time.sleep(SCAN_INTERVAL)


class Handler(BaseHTTPRequestHandler):
    def _send_json(self, payload: dict, status: int = 200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._send_json({"ok": True})

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/health":
            return self._send_json({"ok": True, "status": _STATE["status"]})
        if path == "/api/portfolio":
            with _LOCK:
                return self._send_json(dict(_STATE))
        if path == "/":
            with _LOCK:
                return self._send_json(
                    {
                        "service": "CRT IS KING",
                        "status": _STATE["status"],
                        "symbols": SYMBOLS,
                        "last_scan_ist": _STATE["last_scan_ist"],
                        "telegram_configured": _STATE["telegram_configured"],
                        "summary": _STATE["summary"],
                        "endpoints": ["/health", "/api/portfolio"],
                    }
                )
        return self._send_json({"error": "Not found"}, status=404)

    def log_message(self, format, *args):
        # Keep Koyeb logs clean (skip noisy /health spam)
        if "/health" in (args[0] if args else ""):
            return
        print(f"[http] {self.address_string()} - {format % args}", flush=True)


def main():
    t = threading.Thread(target=_background_loop, daemon=True)
    t.start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"CRT IS KING server listening on port {PORT} (scan every {SCAN_INTERVAL}s)", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
