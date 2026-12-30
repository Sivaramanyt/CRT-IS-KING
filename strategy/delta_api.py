"""Free Delta Exchange India candle fetcher (no API key required)."""

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
import json
import time
import urllib.parse
import urllib.request

BASE_URL = "https://api.india.delta.exchange/v2/history/candles"
IST = timezone(timedelta(hours=5, minutes=30))

RESOLUTION_SECONDS = {
    "15m": 900,
    "1h": 3600,
    "4h": 14400,
    "1d": 86400,
}


@dataclass(frozen=True)
class Candle:
    time: int  # Unix seconds (UTC, candle open time)
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    @property
    def body(self) -> float:
        return abs(self.close - self.open)

    @property
    def range(self) -> float:
        return self.high - self.low

    @property
    def upper_wick(self) -> float:
        return self.high - max(self.open, self.close)

    @property
    def lower_wick(self) -> float:
        return min(self.open, self.close) - self.low

    @property
    def combined_wicks(self) -> float:
        return self.upper_wick + self.lower_wick

    @property
    def midpoint(self) -> float:
        return (self.high + self.low) / 2.0

    @property
    def is_bullish(self) -> bool:
        return self.close > self.open

    @property
    def is_bearish(self) -> bool:
        return self.close < self.open

    @property
    def body_pct(self) -> float:
        return (self.body / self.range * 100.0) if self.range > 0 else 0.0

    def dt_utc(self) -> str:
        return datetime.fromtimestamp(self.time, tz=timezone.utc).strftime("%d %b %H:%M UTC")

    def dt_ist(self) -> str:
        return datetime.fromtimestamp(self.time, tz=IST).strftime("%d %b %I:%M %p IST")


def fetch_candles(
    symbol: str,
    resolution: str = "4h",
    start: int | None = None,
    end: int | None = None,
    days: int = 30,
    exclude_open_candle: bool = True,
    timeout: int = 15,
) -> list[Candle]:
    """Fetch OHLC candles sorted oldest-first from Delta Exchange India.

    Automatically chunks large date ranges so 30+ days of 15m candles work cleanly.
    """
    if resolution not in RESOLUTION_SECONDS:
        raise ValueError(f"Unsupported resolution: {resolution}")

    step = RESOLUTION_SECONDS[resolution]
    now = int(time.time())
    end_ts = end if end is not None else now
    start_ts = start if start is not None else (end_ts - days * 86400)

    # Delta returns up to ~2000 candles per request; chunk safely at 1500 candles.
    chunk_span = step * 1500
    by_time: dict[int, Candle] = {}
    cur = start_ts

    while cur < end_ts:
        nxt = min(cur + chunk_span, end_ts)
        params = urllib.parse.urlencode(
            {
                "resolution": resolution,
                "symbol": symbol,
                "start": cur,
                "end": nxt,
            }
        )
        url = f"{BASE_URL}?{params}"
        req = urllib.request.Request(url, headers={"User-Agent": "CRT-IS-KING/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if not payload.get("success", False):
            raise RuntimeError(f"Delta API error for {symbol} {resolution}: {payload}")
        for row in payload.get("result", []):
            t = int(row["time"])
            by_time[t] = Candle(
                time=t,
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
                volume=float(row.get("volume", 0.0) or 0.0),
            )
        cur = nxt

    candles = [by_time[t] for t in sorted(by_time)]
    if exclude_open_candle and candles and (candles[-1].time + step > now):
        candles = candles[:-1]
    return candles
