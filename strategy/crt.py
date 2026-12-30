"""4H CRT candle detection, 4 manipulation models, key levels (no IFVG), and SMT vs BTC."""

from dataclasses import dataclass
from typing import Literal
from strategy.delta_api import Candle

Direction = Literal["BUY", "SELL"]
ModelName = Literal["2-candle", "3-candle", "multiple-candle", "inside-bar"]


@dataclass(frozen=True)
class KeyLevel:
    kind: Literal["OB", "FVG", "SWING"]
    side: Literal["BULL", "BEAR"]
    low: float
    high: float
    created_idx: int
    created_time: int
    inverted: bool = False  # True means IFVG (explicitly invalid per Rule 3)

    def touched_by(self, candle: Candle) -> bool:
        """True if candle overlaps, touches, or sweeps this key level."""
        return candle.low <= self.high and candle.high >= self.low


@dataclass(frozen=True)
class CRTSetup:
    symbol: str
    direction: Direction
    model: ModelName
    crt_idx: int
    manip_start_idx: int
    manip_end_idx: int
    crt_candle: Candle
    manip_candle: Candle  # The candle making the sweep extreme
    confirm_candle: Candle  # The candle that closes back inside CRT range
    crt_high: float
    crt_low: float
    crt_mid: float
    sweep_extreme: float
    key_level: KeyLevel | None
    smt_vs_btc: str  # "Yes", "No", or "N/A" (for BTCUSD)
    avg_range_ratio: float


def is_crt_candle(
    candles: list[Candle],
    idx: int,
    require_larger_than_avg: bool = True,
    avg_lookback: int = 10,
    min_size_multiplier: float = 1.0,
) -> tuple[bool, float]:
    """Rule 1: Body bigger than combined wicks, optionally bigger than recent average range.

    Returns (is_valid, ratio_to_recent_avg).
    """
    c = candles[idx]
    if c.range <= 0:
        return False, 0.0
    if c.body <= c.combined_wicks:
        return False, 0.0

    start = max(0, idx - avg_lookback)
    prev = candles[start:idx]
    if not prev:
        return True, 1.0
    avg_rng = sum(k.range for k in prev) / len(prev)
    ratio = (c.range / avg_rng) if avg_rng > 0 else 1.0

    if require_larger_than_avg and ratio <= min_size_multiplier:
        return False, ratio
    return True, ratio


def _is_inside_bar(inner: Candle, outer: Candle) -> bool:
    return inner.high <= outer.high and inner.low >= outer.low


def _closed_inside(candle: Candle, crt_high: float, crt_low: float) -> bool:
    return crt_low < candle.close < crt_high


def find_key_levels(candles: list[Candle], up_to_idx: int, lookback: int = 40) -> list[KeyLevel]:
    """Detect valid key levels BEFORE up_to_idx: Order Block, FVG, Previous Swing High/Low.

    Rule 3: IFVG (inverted FVG whose zone has been closed through on the opposite side) is INVALID.
    """
    levels: list[KeyLevel] = []
    start = max(2, up_to_idx - lookback)

    for i in range(start, up_to_idx):
        c0, c1, c2 = candles[i - 2], candles[i - 1], candles[i]

        # 1) Fair Value Gap (FVG) + check if it became an IFVG before up_to_idx
        if c0.high < c2.low:  # Bullish FVG
            low, high = c0.high, c2.low
            inverted = any(candles[j].close < low for j in range(i + 1, up_to_idx))
            if not inverted:
                levels.append(KeyLevel("FVG", "BULL", low, high, i, c2.time, inverted=False))
        elif c0.low > c2.high:  # Bearish FVG
            low, high = c2.high, c0.low
            inverted = any(candles[j].close > high for j in range(i + 1, up_to_idx))
            if not inverted:
                levels.append(KeyLevel("FVG", "BEAR", low, high, i, c2.time, inverted=False))

        # 2) Order Block (OB): last opposite candle before a displacement candle closing past it
        if c1.is_bearish and c2.is_bullish and c2.close > c1.high and c2.body > c2.combined_wicks:
            levels.append(KeyLevel("OB", "BULL", c1.low, c1.high, i - 1, c1.time))
        elif c1.is_bullish and c2.is_bearish and c2.close < c1.low and c2.body > c2.combined_wicks:
            levels.append(KeyLevel("OB", "BEAR", c1.low, c1.high, i - 1, c1.time))

        # 3) Previous Swing High / Low (3-bar fractal)
        if i <= up_to_idx - 2:
            nxt = candles[i]
            if c1.high > c0.high and c1.high > nxt.high:
                levels.append(KeyLevel("SWING", "BEAR", c1.high, c1.high, i - 1, c1.time))
            if c1.low < c0.low and c1.low < nxt.low:
                levels.append(KeyLevel("SWING", "BULL", c1.low, c1.low, i - 1, c1.time))

    return levels


def match_key_level(
    crt_candle: Candle,
    second_candle: Candle,
    levels: list[KeyLevel],
    direction: Direction,
) -> KeyLevel | None:
    """Rule 3: CRT candle or 2nd candle must touch/mitigate/sweep a valid key level.

    BUY setup prefers bullish/support levels (low-side); SELL prefers bearish/resistance levels.
    """
    want_side = "BULL" if direction == "BUY" else "BEAR"
    candidates = [lv for lv in levels if (not lv.inverted) and lv.side == want_side]
    # Prefer the most recent matching OB > FVG > SWING
    priority = {"OB": 3, "FVG": 2, "SWING": 1}
    hits = [lv for lv in candidates if lv.touched_by(crt_candle) or lv.touched_by(second_candle)]
    if not hits:
        return None
    hits.sort(key=lambda lv: (priority[lv.kind], lv.created_idx), reverse=True)
    return hits[0]


def detect_model(
    candles: list[Candle],
    crt_idx: int,
    max_multi_candles: int = 6,
) -> tuple[ModelName, Direction, int, int, Candle, Candle] | None:
    """Rule 2: Detect any of the 4 manipulation models after crt_idx.

    Returns (model, direction, manip_start_idx, confirm_idx, manip_candle, confirm_candle).
    """
    crt = candles[crt_idx]
    hi, lo = crt.high, crt.low
    n = len(candles)
    if crt_idx + 1 >= n:
        return None

    c2 = candles[crt_idx + 1]

    # --- Model 1: 2-candle ---
    sweep_hi = c2.high > hi and _closed_inside(c2, hi, lo)
    sweep_lo = c2.low < lo and _closed_inside(c2, hi, lo)
    if sweep_hi and not sweep_lo:
        return ("2-candle", "SELL", crt_idx + 1, crt_idx + 1, c2, c2)
    if sweep_lo and not sweep_hi:
        return ("2-candle", "BUY", crt_idx + 1, crt_idx + 1, c2, c2)

    # --- Model 2: inside-bar (c2 stays inside CRT, c3 sweeps & closes inside) ---
    if _is_inside_bar(c2, crt) and crt_idx + 2 < n:
        c3 = candles[crt_idx + 2]
        if c3.high > hi and _closed_inside(c3, hi, lo) and not (c3.low < lo):
            return ("inside-bar", "SELL", crt_idx + 1, crt_idx + 2, c3, c3)
        if c3.low < lo and _closed_inside(c3, hi, lo) and not (c3.high > hi):
            return ("inside-bar", "BUY", crt_idx + 1, crt_idx + 2, c3, c3)

    # --- Model 3: 3-candle (c2 sweeps outside without closing inside; c3 closes back inside) ---
    if crt_idx + 2 < n:
        c3 = candles[crt_idx + 2]
        # Bearish sweep (high broken)
        if (c2.high > hi or c3.high > hi) and c2.low >= lo and c3.low >= lo:
            if not _closed_inside(c2, hi, lo) and _closed_inside(c3, hi, lo):
                manip = c2 if c2.high >= c3.high else c3
                return ("3-candle", "SELL", crt_idx + 1, crt_idx + 2, manip, c3)
        # Bullish sweep (low broken)
        if (c2.low < lo or c3.low < lo) and c2.high <= hi and c3.high <= hi:
            if not _closed_inside(c2, hi, lo) and _closed_inside(c3, hi, lo):
                manip = c2 if c2.low <= c3.low else c3
                return ("3-candle", "BUY", crt_idx + 1, crt_idx + 2, manip, c3)

    # --- Model 4: multiple-candle (4..max_multi_candles after CRT sweep then close back inside) ---
    upper_seen = c2.high > hi
    lower_seen = c2.low < lo
    max_end = min(n - 1, crt_idx + max_multi_candles)
    for j in range(crt_idx + 3, max_end + 1):
        window = candles[crt_idx + 1 : j + 1]
        cj = candles[j]
        hi_sweep = any(k.high > hi for k in window)
        lo_sweep = any(k.low < lo for k in window)
        if hi_sweep and not lo_sweep and _closed_inside(cj, hi, lo):
            manip = max(window, key=lambda k: k.high)
            return ("multiple-candle", "SELL", crt_idx + 1, j, manip, cj)
        if lo_sweep and not hi_sweep and _closed_inside(cj, hi, lo):
            manip = min(window, key=lambda k: k.low)
            return ("multiple-candle", "BUY", crt_idx + 1, j, manip, cj)
        if upper_seen and lower_seen:
            break

    return None


def check_smt_vs_btc(
    symbol: str,
    direction: Direction,
    crt_time: int,
    manip_time: int,
    alt_crt_extreme: float,
    alt_sweep_extreme: float,
    btc_by_time: dict[int, Candle] | None,
) -> str:
    """Rule 4: SMT against BTC — only report 'Yes' / 'No' (or 'N/A' for BTCUSD).

    For SELL: alt swept its CRT high while BTC FAILED to sweep its matching high -> SMT = Yes.
    For BUY:  alt swept its CRT low  while BTC FAILED to sweep its matching low  -> SMT = Yes.
    """
    if symbol == "BTCUSD" or not btc_by_time:
        return "N/A"
    btc_crt = btc_by_time.get(crt_time)
    btc_manip = btc_by_time.get(manip_time)
    if not btc_crt or not btc_manip:
        return "No"

    if direction == "SELL":
        alt_swept = alt_sweep_extreme > alt_crt_extreme
        btc_swept = btc_manip.high > btc_crt.high
        return "Yes" if (alt_swept and not btc_swept) else "No"
    else:
        alt_swept = alt_sweep_extreme < alt_crt_extreme
        btc_swept = btc_manip.low < btc_crt.low
        return "Yes" if (alt_swept and not btc_swept) else "No"


def scan_crt_setups(
    symbol: str,
    candles_4h: list[Candle],
    btc_candles_4h: list[Candle] | None = None,
    require_larger_than_avg: bool = True,
    avg_lookback: int = 10,
    min_size_multiplier: float = 1.0,
    require_key_level: bool = True,
    start_idx: int = 10,
) -> list[CRTSetup]:
    """Scan closed 4H candles for valid CRT setups."""
    btc_by_time = {k.time: k for k in btc_candles_4h} if btc_candles_4h else None
    setups: list[CRTSetup] = []
    last_confirm_idx = -1

    for i in range(max(2, start_idx), len(candles_4h) - 1):
        # Avoid stacking overlapping setups from the exact same manipulation leg
        if i <= last_confirm_idx:
            continue
        ok, ratio = is_crt_candle(
            candles_4h,
            i,
            require_larger_than_avg=require_larger_than_avg,
            avg_lookback=avg_lookback,
            min_size_multiplier=min_size_multiplier,
        )
        if not ok:
            continue

        model_hit = detect_model(candles_4h, i)
        if not model_hit:
            continue
        model, direction, manip_start, confirm_idx, manip_candle, confirm_candle = model_hit

        crt = candles_4h[i]
        c2 = candles_4h[i + 1]
        levels = find_key_levels(candles_4h, i)
        hit_level = match_key_level(crt, c2, levels, direction)
        if require_key_level and hit_level is None:
            continue

        sweep_extreme = manip_candle.high if direction == "SELL" else manip_candle.low
        crt_extreme = crt.high if direction == "SELL" else crt.low
        smt = check_smt_vs_btc(
            symbol=symbol,
            direction=direction,
            crt_time=crt.time,
            manip_time=manip_candle.time,
            alt_crt_extreme=crt_extreme,
            alt_sweep_extreme=sweep_extreme,
            btc_by_time=btc_by_time,
        )

        setups.append(
            CRTSetup(
                symbol=symbol,
                direction=direction,
                model=model,
                crt_idx=i,
                manip_start_idx=manip_start,
                manip_end_idx=confirm_idx,
                crt_candle=crt,
                manip_candle=manip_candle,
                confirm_candle=confirm_candle,
                crt_high=crt.high,
                crt_low=crt.low,
                crt_mid=crt.midpoint,
                sweep_extreme=sweep_extreme,
                key_level=hit_level,
                smt_vs_btc=smt,
                avg_range_ratio=round(ratio, 2),
            )
        )
        last_confirm_idx = confirm_idx

    return setups
