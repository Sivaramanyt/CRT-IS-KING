"""Crisp mobile-friendly PNG candlestick chart generator using Pillow (low RAM for Koyeb free plan)."""

from io import BytesIO
from PIL import Image, ImageDraw, ImageFont
from strategy.delta_api import Candle
from strategy.entry_15m import TradePlan


def _fmt_price(p: float) -> str:
    if p >= 1000:
        return f"{p:,.1f}"
    if p >= 1:
        return f"{p:.3f}"
    if p >= 0.1:
        return f"{p:.4f}"
    return f"{p:.5f}"


def _load_font(size: int):
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render_setup_chart_png(plan: TradePlan, candles_4h: list[Candle], width: int = 960, height: int = 540) -> bytes:
    """Render an annotated 4H CRT setup chart as PNG bytes for Telegram sendPhoto."""
    bg = (13, 17, 23)
    panel = (22, 27, 34)
    border = (48, 54, 61)
    text_main = (230, 237, 243)
    text_muted = (139, 148, 158)
    green = (16, 185, 129)
    red = (239, 68, 68)
    blue = (59, 130, 246)
    amber = (245, 158, 11)

    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)

    font_title = _load_font(22)
    font_sub = _load_font(14)
    font_lbl = _load_font(13)
    font_small = _load_font(12)

    s = plan.setup
    is_buy = s.direction == "BUY"
    sig_col = green if is_buy else red

    # Header bar
    draw.rectangle([0, 0, width, 66], fill=panel)
    draw.line([(0, 66), (width, 66)], fill=border, width=1)
    draw.text((24, 14), f"CRT IS KING  |  {s.symbol}  {s.direction}  [{s.model}]", fill=text_main, font=font_title)
    key_txt = s.key_level.kind if s.key_level else "None"
    draw.text(
        (24, 42),
        f"4H CRT: {s.crt_candle.dt_ist()}   |   Entry: {plan.entry_candle.dt_ist()}   |   Key: {key_txt}   |   SMT: {s.smt_vs_btc}",
        fill=text_muted,
        font=font_sub,
    )

    # Chart slice: up to 24 4H candles ending at or just after confirm candle
    crt_pos = next((i for i, c in enumerate(candles_4h) if c.time == s.crt_candle.time), max(0, len(candles_4h) - 10))
    start_i = max(0, crt_pos - 16)
    end_i = min(len(candles_4h), crt_pos + 10)
    view = candles_4h[start_i:end_i]
    if not view:
        view = candles_4h[-24:]

    # Plot bounds
    left, top, right, bottom = 24, 88, width - 118, height - 62
    cw = right - left
    ch = bottom - top
    draw.rectangle([left, top, right, bottom], fill=panel, outline=border, width=1)

    prices = [k.high for k in view] + [k.low for k in view] + [plan.entry_price, plan.sl_price, plan.tp1_price, plan.tp2_price]
    min_p = min(prices)
    max_p = max(prices)
    pad = (max_p - min_p) * 0.08 if max_p > min_p else 1.0
    min_p -= pad
    max_p += pad

    def y_at(p: float) -> int:
        return int(top + (1.0 - (p - min_p) / (max_p - min_p)) * ch)

    step = cw / max(1, len(view))
    bw = max(5, int(step * 0.56))

    # Horizontal grid + right-axis price ticks
    for g in range(5):
        gp = min_p + (max_p - min_p) * g / 4.0
        gy = y_at(gp)
        draw.line([(left, gy), (right, gy)], fill=(33, 38, 45), width=1)
        draw.text((right + 8, gy - 7), _fmt_price(gp), fill=text_muted, font=font_small)

    # Highlight CRT range box
    crt_local = crt_pos - start_i
    box_x0 = int(left + crt_local * step)
    y_hi = y_at(s.crt_high)
    y_lo = y_at(s.crt_low)
    draw.rectangle([box_x0, min(y_hi, y_lo), right, max(y_hi, y_lo)], outline=blue, width=1)

    # Trade level lines helper
    def draw_level(price: float, label: str, col: tuple[int, int, int]):
        y = y_at(price)
        if top <= y <= bottom:
            for x in range(box_x0, right, 10):
                draw.line([(x, y), (min(right, x + 6), y)], fill=col, width=2)
            # Label pill on right margin
            draw.rectangle([right + 4, y - 9, width - 8, y + 9], fill=col)
            draw.text((right + 8, y - 7), f"{label} {_fmt_price(price)}", fill=(255, 255, 255), font=font_small)

    draw_level(plan.sl_price, "SL", red)
    draw_level(plan.entry_price, "EN", text_muted)
    draw_level(plan.tp1_price, "T1", blue)
    draw_level(plan.tp2_price, "T2", green)

    # Draw candles
    for i, k in enumerate(view):
        cx = int(left + i * step + step / 2)
        col = green if k.close >= k.open else red
        draw.line([(cx, y_at(k.high)), (cx, y_at(k.low))], fill=col, width=2)
        yo, yc = y_at(k.open), y_at(k.close)
        y1, y2 = min(yo, yc), max(yo, yc)
        if y2 - y1 < 2:
            y2 = y1 + 2
        draw.rectangle([cx - bw // 2, y1, cx + bw // 2, y2], fill=col)

        if k.time == s.crt_candle.time:
            draw.rectangle([cx - bw // 2 - 3, y_at(k.high) - 3, cx + bw // 2 + 3, y_at(k.low) + 3], outline=amber, width=2)
            draw.text((cx - 12, y_at(k.high) - 18), "CRT", fill=amber, font=font_small)

    # Footer bar
    draw.text(
        (24, height - 40),
        f"Entry {_fmt_price(plan.entry_price)}   |   SL {_fmt_price(plan.sl_price)} (Sweep)   |   "
        f"TP1 {_fmt_price(plan.tp1_price)} (50%->BE)   |   TP2 {_fmt_price(plan.tp2_price)} (1:2 R:R)   |   Gap: {plan.gap_candles}c",
        fill=sig_col,
        font=font_lbl,
    )

    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
