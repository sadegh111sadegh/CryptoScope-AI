"""Long-polling Telegram command worker for on-demand CryptoScope reports.

Run this as a persistent process (not as a short-lived GitHub Actions job):
    python telegram_commands.py
"""
import html
import logging
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

from analysis import build_report
from bot import build_messages
from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
from intelligence import detect_market_regime, detect_divergences
from forecasting import forecast_scenarios
from market_data import get_market_snapshot
from technical_analysis import analyze_market
from telegram_bot import send_message

API_BASE = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"
IRAN_TZ = ZoneInfo("Asia/Tehran")
POLL_TIMEOUT = 30
COMMAND_HISTORY_PATH = os.getenv(
    "CRYPTOSCOPE_COMMAND_HISTORY_PATH",
    "/tmp/cryptoscope_command_forecast_history.json",
)
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("cryptoscope.telegram")


def now_iran():
    return datetime.now(IRAN_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _score(change, multiplier):
    value = _num(change)
    if value is None:
        return None
    return max(-100, min(100, round(value * multiplier)))


def _price(value):
    number = _num(value)
    return "ناموجود" if number is None else f"${number:,.2f}"


def build_quick_message(market, technical, generated_at=None):
    """Build a compact market snapshot without news/options/history work."""
    global_data = market.get("global") or {}
    coins = market.get("coins") or {}
    btc = coins.get("bitcoin") or {}
    stable = market.get("stablecoins") or {}
    tvl = market.get("defi_tvl") or {}
    etf = market.get("etf_flows") or {}
    etf_btc = (etf.get("assets") or {}).get("BTC") or {}
    tech_btc = (technical.get("assets") or {}).get("bitcoin") or {}

    weighted = []
    factors = [
        (_score(global_data.get("market_cap_change_24h"), 7), 2),
        (_score(btc.get("change_7d"), 4), 2),
        (_score(stable.get("change_7d"), 35), 1),
        (_score(tvl.get("change_7d"), 8), 1),
        (_score(etf_btc.get("weekly_usd_m"), 0.12), 2),
        (_score(tech_btc.get("score"), 1), 2),
    ]
    weighted = [(value, weight) for value, weight in factors if value is not None]
    score = None
    if len(weighted) >= 2:
        score = round(sum(value * weight for value, weight in weighted) / sum(weight for _, weight in weighted))

    if score is None:
        direction = "داده کافی نیست"
    elif score >= 15:
        direction = "تمایل صعودی"
    elif score <= -15:
        direction = "تمایل نزولی"
    else:
        direction = "خنثی؛ جهت مشخصی دیده نمی‌شود"

    try:
        regime = detect_market_regime(market, technical)
    except Exception:
        regime = {}
    try:
        divergences = detect_divergences(market, technical)
    except Exception:
        divergences = []
    forecast = forecast_scenarios(score, regime, divergences, len(weighted), 24)

    lines = [
        "⚡ <b>CRYPTOSCOPE AI | گزارش سریع بازار</b>",
        f"🕒 زمان تهیه: <b>{html.escape(generated_at or now_iran())} تهران</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🧭 <b>جهت بازار:</b> {html.escape(direction)}",
        f"📊 <b>امتیاز ترکیبی:</b> {score if score is not None else 'ناموجود'} از ۱۰۰ | شاخص معتبر: {len(weighted)}",
        f"₿ <b>بیت‌کوین:</b> {_price(btc.get('price'))}",
    ]

    if btc.get("change_24h") is not None or btc.get("change_7d") is not None:
        parts = []
        if btc.get("change_24h") is not None:
            parts.append(f"۲۴ ساعت: {float(btc['change_24h']):+.2f}%")
        if btc.get("change_7d") is not None:
            parts.append(f"۷ روز: {float(btc['change_7d']):+.2f}%")
        lines.append(" | ".join(parts))

    if regime.get("label"):
        lines.append(f"🧭 رژیم بازار: <b>{html.escape(str(regime['label']))}</b>")
    if forecast.get("available"):
        probabilities = forecast.get("probabilities") or {}
        lines += [
            "",
            "🔮 <b>سناریوی ۲۴ ساعت آینده</b>",
            f"🟢 صعود: {probabilities.get('up', 0):.1f}% | 🔴 نزول: {probabilities.get('down', 0):.1f}% | ⚪ خنثی: {probabilities.get('neutral', 0):.1f}%",
        ]

    if tech_btc.get("signal"):
        lines += ["", f"📐 تکنیکال BTC: <b>{html.escape(str(tech_btc['signal']))}</b>"]
        daily = (tech_btc.get("timeframes") or {}).get("1d") or {}
        setup = daily.get("entry_setup")
        if setup:
            lines.append(
                f"🎯 ستاپ روزانه: ورود {_price(setup.get('entry'))} | "
                f"حد ضرر {_price(setup.get('stop_loss'))} | هدف {_price(setup.get('take_profit'))}"
            )
        elif daily:
            lines.append("🎯 فعلاً ستاپ ورود روزانه تأیید نشده است.")

    if global_data.get("market_cap_change_24h") is not None:
        lines.append(f"🌐 تغییر ارزش کل بازار در ۲۴ ساعت: {float(global_data['market_cap_change_24h']):+.2f}%")
    fear_greed = market.get("fear_greed") or {}
    if fear_greed.get("value") is not None:
        lines.append(f"😨 ترس و طمع: {fear_greed['value']}/100 ({html.escape(str(fear_greed.get('interpretation', fear_greed.get('label', ''))))})")
    if etf.get("available") and etf_btc.get("weekly_usd_m") is not None:
        lines.append(f"📊 جریان هفتگی ETF بیت‌کوین: {float(etf_btc['weekly_usd_m']):+,.1f} میلیون دلار")
    if stable.get("change_7d") is not None:
        lines.append(f"💵 تغییر عرضه استیبل‌کوین‌ها در ۷ روز: {float(stable['change_7d']):+.2f}%")
    if tvl.get("change_7d") is not None:
        lines.append(f"🌊 تغییر TVL دیفای در ۷ روز: {float(tvl['change_7d']):+.2f}%")

    lines += [
        "",
        "<i>این گزارش خلاصه است؛ خبرها، آپشن‌ها و بررسی کامل فاندامنتال در /report ارائه می‌شوند. احتمال‌ها سناریویی‌اند، نه تضمین یا سیگنال قطعی.</i>",
    ]
    return "\n".join(lines)


def _telegram_call(method, payload=None, timeout=40):
    response = requests.post(
        f"{API_BASE}/{method}",
        json=payload or {},
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram API {method} failed: {data}")
    return data["result"]


def _send_status(text):
    send_message([text])


def _handle_command(command):
    if command == "/report":
        _send_status("⏳ در حال دریافت داده‌های تازه و ساخت گزارش کامل؛ ممکن است کمی زمان ببرد...")
        report = build_report(history_path=COMMAND_HISTORY_PATH)
        messages = build_messages(report)
        if messages:
            messages[0] = messages[0].replace(
                "📡 <b>CRYPTOSCOPE AI | گزارش روزانه بازار</b>",
                "📡 <b>CRYPTOSCOPE AI | گزارش کامل لحظه‌ای</b>",
                1,
            )
            messages[0] = messages[0].replace(
                "━━━━━━━━━━━━━━━━━━━━",
                f"🕒 زمان تهیه: <b>{html.escape(now_iran())} تهران</b>\n━━━━━━━━━━━━━━━━━━━━",
                1,
            )
        send_message(messages)
    elif command == "/quick":
        _send_status("⏳ در حال دریافت سریع وضعیت بازار...")
        market = get_market_snapshot()
        technical = analyze_market()
        _send_status(build_quick_message(market, technical))
    elif command in ("/start", "/help"):
        _send_status(
            "📡 <b>CRYPTOSCOPE AI</b>\n"
            "/report — دریافت گزارش کامل و تازه\n"
            "/quick — دریافت گزارش سریع بازار"
        )


def main():
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        raise RuntimeError("TELEGRAM_BOT_TOKEN و TELEGRAM_CHAT_ID باید در متغیرهای محیطی تنظیم شوند.")

    webhook = _telegram_call("getWebhookInfo")
    if webhook.get("url"):
        raise RuntimeError(
            "برای استفاده از polling باید Webhook تلگرام غیرفعال باشد. "
            "ابتدا webhook فعلی را در تنظیمات ربات حذف کنید."
        )

    _telegram_call("setMyCommands", {"commands": [
        {"command": "report", "description": "گزارش کامل و تازه بازار"},
        {"command": "quick", "description": "گزارش سریع وضعیت بازار"},
        {"command": "help", "description": "راهنمای دستورات"},
    ]})
    log.info("CryptoScope command worker started for configured chat.")

    offset = None
    while True:
        try:
            payload = {"timeout": POLL_TIMEOUT, "allowed_updates": ["message"]}
            if offset is not None:
                payload["offset"] = offset
            updates = _telegram_call("getUpdates", payload, timeout=POLL_TIMEOUT + 10)
            for update in updates:
                offset = update["update_id"] + 1
                message = update.get("message") or {}
                chat = message.get("chat") or {}
                if str(chat.get("id")) != str(TELEGRAM_CHAT_ID):
                    continue
                text = (message.get("text") or "").strip()
                if not text.startswith("/"):
                    continue
                command = text.split()[0].split("@")[0].lower()
                if command not in ("/report", "/quick", "/start", "/help"):
                    continue
                try:
                    _handle_command(command)
                except Exception:
                    log.exception("Command %s failed", command)
                    _send_status("❌ ساخت گزارش ناموفق بود. خطا ثبت شد؛ کمی بعد دوباره تلاش کنید.")
        except KeyboardInterrupt:
            log.info("Stopping CryptoScope command worker.")
            break
        except Exception:
            log.exception("Telegram polling failed; retrying in 5 seconds.")
            time.sleep(5)


if __name__ == "__main__":
    main()
