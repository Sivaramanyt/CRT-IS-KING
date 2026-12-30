"""15m TBS trigger, Model #1 OB entry, SL at sweep extreme, TP1 50% CRT (partial+BE), TP2 1:2 R:R."""

from dataclasses import dataclass
from typing import Literal
from strategy.crt import CRTSetup
from strategy.delta_api import Candle, RESOLUTION_SECONDS

TradeOutcome = Literal["OPEN", "WIN", "LOSS", "BE"]


@dataclass(frozen=True)
class TradePlan:
    setup: CRTSetup
    swing_idx: int
    swing_candle: Candle
    tbs_idx: int
    tbs_candle: Candle
    gap_candles: int  # Number of candles strictly between swing and TBS (2..6)
    ob_candle: Candle  # Model #1 order block candle
    entry_idx: int
    entry_candle: Candle
    entry_price: float
    sl_price: float
    tp1_price: float  # 50% of CRT range -> close 50%, move SL to BE
    tp2_price: float  # 1:2 R:R target
    risk: float
    tp1_partial_pct: float = 50.0
    tp2_rr: float = 2.0


@dataclass(frozen=True)
class TradeResult:
    plan: TradePlan
    outcome: TradeOutcome
    tp1_hit: bool
    exit_price: float
    r_multiple: float
    exit_time: int | None


def _find_model1_ob(
    candles_15m: list[Candle],
    start_idx: int,
    tbs_idx: int,
    direction: str,
) -> Candle | None:
    """Model #1 Order Block: last opposite candle between sweep and TBS candle."""
    for i in range(tbs_idx - 1, max(-1, start_idx - 1), -1):
        c = candles_15m[i]
        if direction == "SELL" and c.is_bullish:
            return c
        if direction == "BUY" and c.is_bearish:
            return c
    return None


def find_15m_entry(
    setup: CRTSetup,
    candles_15m: list[Candle],
    min_gap: int = 2,
    max_gap: int = 6,
    max_search_candles: int = 96,  # up to 24h after manipulation start
    max_entry_wait: int = 12,  # up to 3h after TBS to close past M#1 OB
    tp1_partial_pct: float = 50.0,
    tp2_rr: float = 2.0,
    require_4h_close: bool = True,
) -> TradePlan | None:
    """Find a valid 15m TBS + Model #1 OB entry for a 4H CRT setup.

    Zero-lookahead design:
    - When require_4h_close=True (default), entry is only taken AFTER the 4H confirmation
      candle has actually closed inside the CRT range.
    - When require_4h_close=False, SL is computed strictly from the 15m sweep extreme
      seen UP TO the entry candle (never peeking at future highs/lows).

    Rules enforced:
    - Rule 5 (TBS): 15m candle BODY closes beyond a newer 15m high/low formed past the CRT level
      (wick only is invalid), with 2 to 6 candles strictly between that swing candle and TBS.
    - Rule 6 (Entry): 15m candle closes beyond Model #1 (OB candle).
    - Confirmed Q1: SL at sweep high (SELL) / sweep low (BUY).
    - Rule 7 + Q2: TP1 = 50% CRT (close 50%, move SL to BE), TP2 = 1:2 R:R.
    """
    if not candles_15m:
        return None

    window_start_ts = setup.manip_candle.time
    confirm_close_ts = setup.confirm_candle.time + RESOLUTION_SECONDS["4h"]

    # Find indices inside 15m array covering the manipulation window
    start_i = None
    for i, c in enumerate(candles_15m):
        if c.time >= window_start_ts:
            start_i = i
            break
    if start_i is None:
        return None

    search_end = min(len(candles_15m), start_i + max_search_candles)

    # Track swing candle past the CRT level
    for s_idx in range(start_i, search_end):
        sc = candles_15m[s_idx]
        if sc.time > confirm_close_ts + RESOLUTION_SECONDS["4h"] * 3:
            break

        if setup.direction == "SELL":
            # Must be a newer 15m high past CRT high
            if sc.high <= setup.crt_high:
                continue
            ref_level = sc.low  # TBS must close body below this swing candle's low
            for gap in range(min_gap, max_gap + 1):
                t_idx = s_idx + gap + 1
                if t_idx >= len(candles_15m):
                    break
                tc = candles_15m[t_idx]
                # Body close check (Rule 5): wick-only past ref_level does NOT count.
                if tc.close < ref_level and tc.is_bearish:
                    ob = _find_model1_ob(candles_15m, s_idx, t_idx, "SELL")
                    if ob is None:
                        ob = sc
                    entry_idx = None
                    for e_idx in range(t_idx, min(len(candles_15m), t_idx + max_entry_wait + 1)):
                        ec_try = candles_15m[e_idx]
                        if require_4h_close and ec_try.time < confirm_close_ts:
                            continue
                        if ec_try.close < ob.low:
                            entry_idx = e_idx
                            break
                    if entry_idx is None:
                        continue
                    ec = candles_15m[entry_idx]
                    entry_price = ec.close
                    if require_4h_close:
                        sl_price = setup.sweep_extreme
                    else:
                        sl_price = max(k.high for k in candles_15m[start_i : entry_idx + 1])
                    if sl_price <= entry_price:
                        continue
                    risk = sl_price - entry_price
                    tp1_price = setup.crt_mid
                    if tp1_price >= entry_price:
                        continue
                    tp2_price = entry_price - risk * tp2_rr
                    return TradePlan(
                        setup=setup,
                        swing_idx=s_idx,
                        swing_candle=sc,
                        tbs_idx=t_idx,
                        tbs_candle=tc,
                        gap_candles=gap,
                        ob_candle=ob,
                        entry_idx=entry_idx,
                        entry_candle=ec,
                        entry_price=entry_price,
                        sl_price=sl_price,
                        tp1_price=tp1_price,
                        tp2_price=tp2_price,
                        risk=risk,
                        tp1_partial_pct=tp1_partial_pct,
                        tp2_rr=tp2_rr,
                    )
        else:  # BUY
            if sc.low >= setup.crt_low:
                continue
            ref_level = sc.high  # TBS must close body above this swing candle's high
            for gap in range(min_gap, max_gap + 1):
                t_idx = s_idx + gap + 1
                if t_idx >= len(candles_15m):
                    break
                tc = candles_15m[t_idx]
                if tc.close > ref_level and tc.is_bullish:
                    ob = _find_model1_ob(candles_15m, s_idx, t_idx, "BUY")
                    if ob is None:
                        ob = sc
                    entry_idx = None
                    for e_idx in range(t_idx, min(len(candles_15m), t_idx + max_entry_wait + 1)):
                        ec_try = candles_15m[e_idx]
                        if require_4h_close and ec_try.time < confirm_close_ts:
                            continue
                        if ec_try.close > ob.high:
                            entry_idx = e_idx
                            break
                    if entry_idx is None:
                        continue
                    ec = candles_15m[entry_idx]
                    entry_price = ec.close
                    if require_4h_close:
                        sl_price = setup.sweep_extreme
                    else:
                        sl_price = min(k.low for k in candles_15m[start_i : entry_idx + 1])
                    if sl_price >= entry_price:
                        continue
                    risk = entry_price - sl_price
                    tp1_price = setup.crt_mid
                    if tp1_price <= entry_price:
                        continue
                    tp2_price = entry_price + risk * tp2_rr
                    return TradePlan(
                        setup=setup,
                        swing_idx=s_idx,
                        swing_candle=sc,
                        tbs_idx=t_idx,
                        tbs_candle=tc,
                        gap_candles=gap,
                        ob_candle=ob,
                        entry_idx=entry_idx,
                        entry_candle=ec,
                        entry_price=entry_price,
                        sl_price=sl_price,
                        tp1_price=tp1_price,
                        tp2_price=tp2_price,
                        risk=risk,
                        tp1_partial_pct=tp1_partial_pct,
                        tp2_rr=tp2_rr,
                    )

    return None


def simulate_trade(plan: TradePlan, candles_15m: list[Candle]) -> TradeResult:
    """Simulate outcome after entry using 50% partial at TP1 + BE SL + 1:2 R:R TP2.

    Worst-case conservative rule: if SL and TP touch on the same candle, SL triggers first.
    """
    is_buy = plan.setup.direction == "BUY"
    partial_frac = plan.tp1_partial_pct / 100.0
    rem_frac = 1.0 - partial_frac
    tp1_hit = False
    active_sl = plan.sl_price
    tp1_r = (abs(plan.tp1_price - plan.entry_price) / plan.risk) if plan.risk > 0 else 0.0

    for c in candles_15m[plan.entry_idx + 1 :]:
        sl_hit = (c.low <= active_sl) if is_buy else (c.high >= active_sl)
        t1_hit = (not tp1_hit) and ((c.high >= plan.tp1_price) if is_buy else (c.low <= plan.tp1_price))
        t2_hit = (c.high >= plan.tp2_price) if is_buy else (c.low <= plan.tp2_price)

        if sl_hit:
            if tp1_hit:
                # Remaining 50% closed at breakeven; partial profit locked at TP1.
                realized_r = partial_frac * tp1_r
                return TradeResult(plan, "BE", True, active_sl, round(realized_r, 2), c.time)
            return TradeResult(plan, "LOSS", False, active_sl, -1.0, c.time)

        if t1_hit:
            tp1_hit = True
            active_sl = plan.entry_price  # Move SL to breakeven immediately

        if t2_hit:
            if tp1_hit:
                realized_r = partial_frac * tp1_r + rem_frac * plan.tp2_rr
            else:
                realized_r = plan.tp2_rr
            return TradeResult(plan, "WIN", True, plan.tp2_price, round(realized_r, 2), c.time)

    # Still open
    last_close = candles_15m[-1].close if candles_15m else plan.entry_price
    if tp1_hit:
        return TradeResult(plan, "OPEN", True, last_close, round(partial_frac * tp1_r, 2), None)
    return TradeResult(plan, "OPEN", False, last_close, 0.0, None)
