"""Zero-dependency Telegram Bot alert sender (supports text + PNG chart screenshot)."""

import json
import os
import urllib.parse
import urllib.request
from strategy.entry_15m import TradePlan, TradeResult


def _fmt_price(p: float) -> str:
    if p >= 1000:
        return f"{p:,.1f}"
    if p >= 1:
        return f"{p:.4f}"
    if p >= 0.01:
        return f"{p:.5f}"
    return f"{p:.7f}"


def get_telegram_config() -> tuple[str, str]:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    return token, chat_id


def is_configured() -> bool:
    token, chat_id = get_telegram_config()
    return bool(token and chat_id)


def send_message(text: str, timeout: int = 15) -> bool:
    token, chat_id = get_telegram_config()
    if not token or not chat_id:
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode(
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        }
    ).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        return bool(res.get("ok"))


def send_photo(photo_png: bytes, caption: str, filename: str = "crt_setup.png", timeout: int = 20) -> bool:
    token, chat_id = get_telegram_config()
    if not token or not chat_id:
        return False
    boundary = "----CRTIsKingBoundary94726"
    parts: list[bytes] = []

    def add_field(name: str, value: str):
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode("utf-8")
        )

    add_field("chat_id", chat_id)
    add_field("caption", caption[:1024])
    add_field("parse_mode", "HTML")
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="photo"; filename="{filename}"\r\n'
        f"Content-Type: image/png\r\n\r\n".encode("utf-8")
        + photo_png
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)

    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        return bool(res.get("ok"))


def format_entry_alert(plan: TradePlan) -> str:
    s = plan.setup
    icon = "🟢 BUY" if s.direction == "BUY" else "🔴 SELL"
    key_txt = f"{s.key_level.kind} ({s.key_level.side})" if s.key_level else "None"
    return (
        f"<b>{icon} SETUP · {s.symbol}</b> (Delta India)\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"<b>Model:</b> {s.model} (4H)\n"
        f"<b>Key Level:</b> {key_txt}\n"
        f"<b>SMT vs BTC:</b> {s.smt_vs_btc}\n"
        f"<b>15m TBS:</b> Body Close ({plan.gap_candles}c gap)\n"
        f"<b>4H CRT:</b> {s.crt_candle.dt_ist()}\n"
        f"<b>Entry Time:</b> {plan.entry_candle.dt_ist()}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"<b>Entry (M#1 OB):</b> <code>{_fmt_price(plan.entry_price)}</code>\n"
        f"<b>SL (Sweep):</b> <code>{_fmt_price(plan.sl_price)}</code>\n"
        f"<b>TP1 (50% CRT):</b> <code>{_fmt_price(plan.tp1_price)}</code> → Close 50%, SL to BE\n"
        f"<b>TP2 (1:2 R:R):</b> <code>{_fmt_price(plan.tp2_price)}</code>"
    )


def format_outcome_alert(res: TradeResult) -> str:
    s = res.plan.setup
    if res.outcome == "WIN":
        head = f"✅ <b>WIN (TP2 HIT) · {s.symbol}</b>"
    elif res.outcome == "BE":
        head = f"🟡 <b>BREAKEVEN (SL @ Entry) · {s.symbol}</b>"
    else:
        head = f"❌ <b>LOSS (SL HIT) · {s.symbol}</b>"
    return (
        f"{head}\n"
        f"Direction: {s.direction} [{s.model}]\n"
        f"Entry: <code>{_fmt_price(res.plan.entry_price)}</code> → Exit: <code>{_fmt_price(res.exit_price)}</code>\n"
        f"<b>Result:</b> {res.r_multiple:+.2f}R"
    )
