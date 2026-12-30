"""Live 8-coin Delta Exchange India CRT + TBS scanner & backtest report."""

import argparse
import json
from strategy import SYMBOLS
from strategy.crt import scan_crt_setups
from strategy.delta_api import fetch_candles
from strategy.entry_15m import find_15m_entry, simulate_trade


def fmt_price(p: float) -> str:
    if p >= 1000:
        return f"{p:,.1f}"
    if p >= 1:
        return f"{p:.4f}"
    if p >= 0.01:
        return f"{p:.5f}"
    return f"{p:.7f}"


def run_scan(days: int = 30, save_json: str | None = None) -> dict:
    print(f"Fetching {days} days of 4H & 15m candles from Delta Exchange India...")
    btc_4h = fetch_candles("BTCUSD", resolution="4h", days=days + 10)

    raw_4h_total = 0
    filtered_4h_total = 0
    all_results = []
    per_coin = []

    for sym in SYMBOLS:
        c4h = btc_4h if sym == "BTCUSD" else fetch_candles(sym, resolution="4h", days=days + 10)
        c15m = fetch_candles(sym, resolution="15m", days=days + 3)

        # Count raw (no size filter) vs filtered (with size filter) for comparison
        raw_setups = scan_crt_setups(
            sym, c4h, btc_candles_4h=btc_4h, require_larger_than_avg=False, require_key_level=True
        )
        filt_setups = scan_crt_setups(
            sym, c4h, btc_candles_4h=btc_4h, require_larger_than_avg=True, require_key_level=True
        )
        raw_4h_total += len(raw_setups)
        filtered_4h_total += len(filt_setups)

        coin_trades = []
        for s in filt_setups:
            plan = find_15m_entry(s, c15m)
            if plan is None:
                continue
            res = simulate_trade(plan, c15m)
            coin_trades.append(res)
            all_results.append(res)

        w = sum(1 for r in coin_trades if r.outcome == "WIN")
        l = sum(1 for r in coin_trades if r.outcome == "LOSS")
        be = sum(1 for r in coin_trades if r.outcome == "BE")
        op = sum(1 for r in coin_trades if r.outcome == "OPEN")
        net_r = round(sum(r.r_multiple for r in coin_trades), 2)
        per_coin.append(
            {
                "symbol": sym,
                "raw_4h": len(raw_setups),
                "filtered_4h": len(filt_setups),
                "entries_15m": len(coin_trades),
                "wins": w,
                "losses": l,
                "be": be,
                "open": op,
                "net_r": net_r,
            }
        )
        print(
            f"  {sym:<8} | 4H raw={len(raw_setups):>2} -> sized={len(filt_setups):>2} "
            f"| 15m entries={len(coin_trades):>2} (W:{w} L:{l} BE:{be} O:{op}) NetR={net_r:+.2f}R"
        )

    all_results.sort(key=lambda r: r.plan.entry_candle.time, reverse=True)
    wins = sum(1 for r in all_results if r.outcome == "WIN")
    losses = sum(1 for r in all_results if r.outcome == "LOSS")
    bes = sum(1 for r in all_results if r.outcome == "BE")
    opens = sum(1 for r in all_results if r.outcome == "OPEN")
    decided = wins + losses
    win_rate = round((wins / decided * 100.0), 1) if decided else 0.0
    net_r = round(sum(r.r_multiple for r in all_results), 2)

    print("\n=== SUMMARY ===")
    print(f"4H setups cut from {raw_4h_total} (no size filter) -> {filtered_4h_total} (larger than avg)")
    print(f"15m Confirmed Trades: {len(all_results)} | W:{wins} L:{losses} BE:{bes} Open:{opens}")
    print(f"Win Rate (excl BE): {win_rate}% | Net R: {net_r:+.2f}R")

    print("\n=== LATEST SETUPS TO CHECK ON YOUR DELTA CHART (IST) ===")
    for r in all_results[:8]:
        p = r.plan
        s = p.setup
        lv = f"{s.key_level.kind}({s.key_level.side})" if s.key_level else "None"
        print(
            f"- {s.symbol} {s.direction} [{s.model}] | {r.outcome} ({r.r_multiple:+.2f}R) | "
            f"CRT: {s.crt_candle.dt_ist()} | Entry: {p.entry_candle.dt_ist()} @ {fmt_price(p.entry_price)} | "
            f"SL: {fmt_price(p.sl_price)} | TP1(50%): {fmt_price(p.tp1_price)} | TP2(2R): {fmt_price(p.tp2_price)} | "
            f"Key: {lv} | SMT: {s.smt_vs_btc} | Gap: {p.gap_candles}c"
        )

    report = {
        "days": days,
        "raw_4h_total": raw_4h_total,
        "filtered_4h_total": filtered_4h_total,
        "total_trades": len(all_results),
        "wins": wins,
        "losses": losses,
        "breakeven": bes,
        "open": opens,
        "win_rate": win_rate,
        "net_r": net_r,
        "per_coin": per_coin,
        "recent_trades": [
            {
                "symbol": r.plan.setup.symbol,
                "direction": r.plan.setup.direction,
                "model": r.plan.setup.model,
                "outcome": r.outcome,
                "r_multiple": r.r_multiple,
                "crt_ist": r.plan.setup.crt_candle.dt_ist(),
                "sweep_ist": r.plan.setup.manip_candle.dt_ist(),
                "entry_ist": r.plan.entry_candle.dt_ist(),
                "entry": r.plan.entry_price,
                "sl": r.plan.sl_price,
                "tp1": r.plan.tp1_price,
                "tp2": r.plan.tp2_price,
                "key_level": r.plan.setup.key_level.kind if r.plan.setup.key_level else None,
                "smt_vs_btc": r.plan.setup.smt_vs_btc,
                "tbs_gap": r.plan.gap_candles,
            }
            for r in all_results[:30]
        ],
    }

    if save_json:
        with open(save_json, "w") as f:
            json.dump(report, f, indent=2)
        print(f"\nSaved JSON report -> {save_json}")
    return report


def main():
    parser = argparse.ArgumentParser(description="CRT IS KING Delta Exchange India scanner")
    parser.add_argument("--days", type=int, default=30, help="Lookback days (default: 30)")
    parser.add_argument("--save-json", type=str, default=None, help="Save JSON report path")
    args = parser.parse_args()
    run_scan(days=args.days, save_json=args.save_json)


if __name__ == "__main__":
    main()
