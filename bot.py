import html
from datetime import datetime
from zoneinfo import ZoneInfo

from analysis import build_report
from telegram_bot import send_message
from squeeze import evaluate_squeeze


def trend_label(value):
    if value is None:
        return "اطلاعات کافی نداریم"
    value = float(value)
    if value >= 3:
        return "خیلی زیاد رشد کرده"
    if value >= 1:
        return "رشد خوبی داشته"
    if value >= 0.2:
        return "کمی رشد کرده"
    if value > -0.2:
        return "تقریباً بدون تغییر بوده"
    if value > -1:
        return "کمی افت کرده"
    if value > -3:
        return "افت قابل توجهی داشته"
    return "شدیداً افت کرده"


def flow_label(value):
    if value is None:
        return "نامشخص"
    amount = float(value)
    if abs(amount) < 1:
        return "تقریباً بدون ورود یا خروج"
    strength = "زیاد" if abs(amount) >= 100 else "متوسط" if abs(amount) >= 25 else "کم"
    return ("ورود پول " if amount > 0 else "خروج پول ") + strength


def fear_bar(value):
    filled = max(0, min(10, round(value / 10)))
    return "🟥" * filled + "⬜" * (10 - filled)


def format_news_time(value):
    if not value:
        return "نامشخص"
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=ZoneInfo("UTC"))
        return parsed.astimezone(ZoneInfo("Asia/Tehran")).strftime("%H:%M")
    except (TypeError, ValueError, OverflowError):
        return "نامشخص"


def format_expiry_details(expiry_raw, now=None):
    if not isinstance(expiry_raw, str) or not expiry_raw.strip():
        return None
    try:
        expiry_utc = datetime.fromisoformat(expiry_raw.replace("Z", "+00:00"))
        if expiry_utc.tzinfo is None:
            expiry_utc = expiry_utc.replace(tzinfo=ZoneInfo("UTC"))
        expiry_local = expiry_utc.astimezone(ZoneInfo("Asia/Tehran"))
        now_utc = now or datetime.now(ZoneInfo("UTC"))
        if now_utc.tzinfo is None:
            now_utc = now_utc.replace(tzinfo=ZoneInfo("UTC"))
        remaining = int((expiry_utc - now_utc.astimezone(ZoneInfo("UTC"))).total_seconds())
        if remaining <= 0:
            countdown = "سررسید انجام شده"
        else:
            days, rem = divmod(remaining, 86400)
            hours, rem = divmod(rem, 3600)
            minutes = rem // 60
            parts = []
            if days:
                parts.append(f"{days} روز")
            if hours:
                parts.append(f"{hours} ساعت")
            if minutes or not parts:
                parts.append(f"{max(1, minutes)} دقیقه")
            countdown = " و ".join(parts) + " دیگر"
        return {
            "date": expiry_local.strftime("%Y-%m-%d"),
            "clock_24h": expiry_local.strftime("%H:%M"),
            "clock_ampm": expiry_local.strftime("%I:%M %p"),
            "countdown": countdown,
        }
    except (TypeError, ValueError, OverflowError):
        return None


def build_messages(report):
    market = report["market"]
    global_data = market.get("global") or {}
    stable = market.get("stablecoins")
    tvl = market.get("defi_tvl")
    btc = market.get("coins", {}).get("bitcoin", {})
    fg = market.get("fear_greed")
    usable = sum(1 for item in report.get("factors", []) if item.get("score") is not None)

    lines = [
        "📡 <b>CRYPTOSCOPE AI | گزارش روزانه بازار</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🧭 <b>جمع‌بندی:</b> {html.escape(report['direction'])}",
        f"🔎 <b>اطمینان:</b> {html.escape(str(report['confidence']))} | بر پایه {usable} شاخص قابل استفاده",
    ]

    regime = report.get("market_regime") or {}
    forecast = report.get("forecast") or {}
    if regime.get("label"):
        lines += ["", "🧭 <b>رژیم بازار</b>", html.escape(regime["label"]) + " | نوسان: " + html.escape(str(regime.get("volatility_state", "نامشخص")))]
        for evidence in (regime.get("evidence") or [])[:3]:
            lines.append("  ◦ " + html.escape(str(evidence)))
    if forecast.get("available"):
        probs = forecast.get("probabilities") or {}
        lines += [
            "", "🔮 <b>سناریوهای احتمالی ۲۴ ساعت آینده</b>",
            f"🟢 صعودی: {probs.get('up', 0):.1f}% | 🔴 نزولی: {probs.get('down', 0):.1f}% | ⚪ خنثی: {probs.get('neutral', 0):.1f}%",
            "<i>" + html.escape(forecast.get("note", "برآورد سناریویی؛ نه سیگنال قطعی")) + "</i>",
        ]
    divergences = report.get("divergences") or []
    if divergences:
        lines += ["", "📌 <b>نشانه‌های مهم بازار</b>"]
        for item in divergences[:3]:
            direction = str(item.get("type", "")).lower()
            marker = "🔴" if direction == "bearish" else "🟢" if direction == "bullish" else "🟡"
            detail = str(item.get("detail", "")).replace("واگرایی تقاضا", "ضعف احتمالی تقاضا").replace("واگرایی", "اختلاف روند")
            lines.append(marker + " <b>" + html.escape(item.get("name", "")) + "</b>: " + html.escape(detail))
    performance = report.get("forecast_performance") or {}
    if performance.get("settled", 0):
        brier = performance.get("brier_score")
        accuracy = performance.get("directional_accuracy")
        perf_text = f"ارزیابی {performance['settled']} پیش‌بینی بالغ‌شده"
        if accuracy is not None:
            perf_text += f" | دقت جهت: {accuracy:.1f}%"
        if brier is not None:
            perf_text += f" | Brier: {brier:.3f}"
        lines += ["", "🧪 <b>ارزیابی عملکرد مدل</b>", perf_text]
    if report.get("confidence") == "در حال ارزیابی":
        lines.append("اطمینان پیش‌بینی هنوز کالیبره نشده؛ تاریخچه کافی برای اعلام دقت معتبر وجود ندارد.")

    market_lines = []
    market_cap_change = global_data.get("market_cap_change_24h")
    btc_24h = btc.get("change_24h")
    btc_7d = btc.get("change_7d")
    if market_cap_change is not None:
        market_lines.append(f"• ارزش کل بازار: در ۲۴ ساعت گذشته {trend_label(market_cap_change)}")
    if btc_24h is not None or btc_7d is not None:
        parts = []
        if btc_24h is not None:
            parts.append("امروز " + trend_label(btc_24h))
        if btc_7d is not None:
            parts.append("این هفته " + trend_label(btc_7d))
        market_lines.append("• بیت‌کوین: " + " | ".join(parts))
    if market_lines:
        lines += ["", "💹 <b>نمای کلی بازار</b>"] + market_lines

    if fg and fg.get("value") is not None:
        value = int(fg["value"])
        lines += ["", "😨 <b>ترس و طمع بازار</b>", f"{fear_bar(value)}  <b>{html.escape(str(fg.get('interpretation', '')))} | {value}/100</b>"]

    liquidity_lines = []
    if stable and stable.get("change_7d") is not None:
        liquidity_lines.append(f"• پول آماده ورود به بازار: {trend_label(stable['change_7d'])}")
    if tvl and tvl.get("change_7d") is not None:
        liquidity_lines.append(f"• سرمایه داخل پروژه‌های دیفای: {trend_label(tvl['change_7d'])}")
    if liquidity_lines:
        lines += ["", "🌊 <b>نقدینگی و سرمایه در اکوسیستم</b>"] + liquidity_lines

    etf = market.get("etf_flows") or {}
    etf_lines = []
    if etf.get("available"):
        for symbol, label in (("BTC", "بیت‌کوین"), ("ETH", "اتریوم"), ("SOL", "سولانا")):
            flow = (etf.get("assets") or {}).get(symbol)
            if not flow:
                continue
            parts = []
            daily = flow.get("daily_usd_m")
            weekly = flow.get("weekly_usd_m")
            if daily is not None:
                parts.append("امروز " + flow_label(daily))
            if weekly is not None:
                parts.append("این هفته " + flow_label(weekly))
            if parts:
                etf_lines.append(f"• {label}: " + " | ".join(parts))
    if etf_lines:
        lines += ["", "📊 <b>جریان ورود و خروج پول ETF</b>"] + etf_lines

    derivatives = report.get("derivatives") or {}
    derivative_assets = derivatives.get("assets") or {}
    if derivative_assets:
        lines += ["", "⚖️ <b>اهرم و جریان خریدوفروش | BTC · ETH · ADA</b>"]
        for ticker, label in (("BTC", "بیت‌کوین"), ("ETH", "اتریوم"), ("ADA", "کاردانو")):
            item = derivative_assets.get(ticker) or {}
            if not item.get("available"):
                continue
            details = []
            oi_change = item.get("oi_change_4h_pct")
            funding = item.get("funding_rate")
            buy_share = item.get("spot_buy_share_pct")
            if oi_change is not None:
                oi_state = "افزایش موقعیت‌های باز" if oi_change >= 1 else "کاهش موقعیت‌های باز" if oi_change <= -1 else "تقریباً ثابت"
                details.append(f"OI چهار ساعت: {oi_change:+.2f}% ({oi_state})")
            if funding is not None:
                funding_pct = funding * 100
                funding_state = "لانگ‌ها به شورت‌ها Funding می‌پردازند" if funding > 0.0003 else "شورت‌ها به لانگ‌ها Funding می‌پردازند" if funding < -0.0003 else "Funding نزدیک صفر است"
                details.append(f"Funding: {funding_pct:+.4f}% ({funding_state})")
            if buy_share is not None:
                spot_state = "غلبه خرید اسپات" if buy_share >= 52 else "غلبه فروش اسپات" if buy_share <= 48 else "خریدوفروش اسپات متعادل"
                details.append(f"سهم خرید آخرین معاملات اسپات: {buy_share:.1f}% ({spot_state})")
            if details:
                lines.append(f"• <b>{label}:</b> " + " | ".join(details))
        lines.append("<i>منبع: OKX | OI تغییر ۴ساعته؛ جریان اسپات بر اساس معاملات اخیر است.</i>")

        lines += ["", "🚀 <b>آمادگی جهش یا ریزش شارپ</b>"]
        for ticker, label in (("BTC", "بیت‌کوین"), ("ETH", "اتریوم"), ("ADA", "کاردانو")):
            item = derivative_assets.get(ticker) or {}
            assessment = evaluate_squeeze(item)
            short = assessment["short_squeeze"]
            long = assessment["long_squeeze"]
            if assessment["evidence_available"] < 3:
                lines.append(f"• <b>{label}:</b> داده کافی برای ارزیابی جهش وجود ندارد.")
                continue
            if short["score"] >= 3:
                explanation = "آمادگی برای Short Squeeze؛ شکست مقاومت هنوز تأیید نشده"
                if short["confirmed"]:
                    explanation = "شکست مقاومت با حجم؛ شروع حرکت تأیید شده"
                lines.append(f"• <b>{label}:</b> 🟢 احتمال جهش صعودی — {short['label']} ({short['score']}/5 نشانه)")
                lines.append("  " + explanation)
            elif long["score"] >= 3:
                explanation = "آمادگی برای Long Squeeze؛ شکست حمایت هنوز تأیید نشده"
                if long["confirmed"]:
                    explanation = "شکست حمایت با حجم؛ شروع حرکت تأیید شده"
                lines.append(f"• <b>{label}:</b> 🔴 احتمال ریزش شارپ — {long['label']} ({long['score']}/5 نشانه)")
                lines.append("  " + explanation)
            else:
                best = max(short["score"], long["score"])
                lines.append(f"• <b>{label}:</b> نشانه کافی برای جهش یا ریزش شارپ دیده نمی‌شود ({best}/5).")
            resistance = item.get("resistance_20_15m")
            support = item.get("support_20_15m")
            volume_ratio = item.get("volume_ratio_15m")
            if resistance is not None and support is not None:
                lines.append(f"  محدوده ۵ ساعت اخیر — مقاومت: {resistance:,.6g} | حمایت: {support:,.6g}")
            if volume_ratio is not None:
                lines.append(f"  حجم کندل ۱۵ دقیقه‌ای نسبت به میانگین ۲۰ کندل: {volume_ratio:.2f} برابر")
        lines.append("<i>امتیازها شمارش نشانه‌ها هستند، نه درصد احتمال آماری.</i>")

    options = report.get("options_expiry") or {}
    if options.get("available"):
        lines += ["", "🧨 <b>سررسید آپشن‌ها | Deribit</b>"]
        lines.append(f"سهم OI سررسیدشونده در ۲۴ ساعت آینده: <b>{options.get('oi_expiring_24h_pct', 0):.1f}%</b> | ریسک کلی سررسید: <b>{html.escape(str(options.get('expiry_risk', 'نامشخص')))}</b>")
        for symbol, label in (("BTC", "بیت‌کوین"), ("ETH", "اتریوم")):
            expiries = (options.get("assets") or {}).get(symbol) or []
            if not expiries:
                continue
            item = expiries[0]
            expiry_details = format_expiry_details(item.get("expiry"))
            if expiry_details:
                expiry_date = expiry_details["date"]
                iran_clock = expiry_details["clock_24h"]
                iran_clock_ampm = expiry_details["clock_ampm"]
                countdown = expiry_details["countdown"]
            else:
                expiry_date = item.get("expiry_date", "نامشخص")
                iran_clock = iran_clock_ampm = countdown = "نامشخص"
            ratio = item.get("put_call_ratio")
            if ratio is None:
                ratio_text, ratio_marker = "نامشخص", "⚪"
            elif ratio >= 1.3:
                ratio_text, ratio_marker = f"{ratio:.2f}", "🔴"
            elif ratio <= 0.75:
                ratio_text, ratio_marker = f"{ratio:.2f}", "🟢"
            else:
                ratio_text, ratio_marker = f"{ratio:.2f}", "🟡"
            lines += [
                f"• <b>{label}</b>",
                f"  📅 <b>{html.escape(expiry_date)}</b>",
                f"  🕒 <b>{iran_clock} ({html.escape(iran_clock_ampm)})</b>",
                f"  ⏳ <b>{html.escape(countdown)}</b>",
                f"  OI حجم: <b>{item.get('total_oi', 0):,.2f} {symbol}</b> | Put/Call: <b>{ratio_marker} {ratio_text}</b>",
            ]

    network = report.get("network") or {}
    network_lines = []
    for key, label in (("n-transactions", "تعداد تراکنش‌ها"), ("hash-rate", "قدرت محاسباتی شبکه")):
        item = network.get(key)
        if item and item.get("change_7d") is not None:
            network_lines.append(f"• {label}: در مقایسه با حدود ۷ روز قبل {trend_label(item['change_7d'])}")
    if network_lines:
        lines += ["", "⛓️ <b>وضعیت شبکه بیت‌کوین</b>"] + network_lines

    technical = report.get("technical") or {}
    technical_lines = []
    assets = technical.get("assets") or {}
    for asset_id in ("bitcoin", "ethereum", "solana"):
        asset = assets.get(asset_id) or {}
        name = html.escape(asset.get("name", asset_id))
        timeframes = asset.get("timeframes") or {}
        if asset.get("score") is not None:
            technical_lines.append(f"• <b>{name}:</b> {html.escape(asset.get('signal', 'نامشخص'))} | اجماع {asset['score']}/100")
        for interval in ("1d", "4h", "1h"):
            item = timeframes.get(interval)
            if not item:
                continue
            details = []
            if item.get("rsi14") is not None:
                details.append(f"RSI {item['rsi14']:.1f}")
            if item.get("ema20") is not None:
                details.append(f"EMA20 {item['ema20']:,.2f}")
            if item.get("macd_histogram") is not None:
                macd = item["macd_histogram"]
                details.append("MACD مثبت" if macd > 0 else "MACD منفی" if macd < 0 else "MACD خنثی")
            status = html.escape(item.get("signal", "نامشخص"))
            technical_lines.append(f"  ◦ {name} | {interval}: {status}" + (" | " + " | ".join(details) if details else ""))
    if technical_lines:
        lines += ["", "📐 <b>تحلیل تکنیکال چندتایم‌فریمی</b>"] + technical_lines

    factors = [item for item in report.get("factors", []) if item.get("score") is not None and item.get("detail")]
    if factors:
        lines += ["", "🧠 <b>تفسیر عوامل اثرگذار</b>"]
        for factor in factors:
            lines.append(f"• <b>{html.escape(factor['name'])}:</b> {html.escape(factor['detail'])}")

    horizon = report.get("horizon")
    if horizon and not any(term in str(horizon) for term in ("داده کافی", "اطلاعات کافی", "نامشخص")):
        lines += ["", "⏳ <b>افق احتمالی روند</b>", html.escape(str(horizon))]

    important_news = report.get("important_news") or []
    if important_news:
        lines += ["", "🚨 <b>خبرهای مهم ۴۸ ساعت اخیر</b>"]
        for item in important_news[:3]:
            summary = html.escape(str(item.get("summary_fa") or "").strip())
            impact = html.escape(str(item.get("impact_fa") or "").strip())
            if not summary:
                continue
            if item.get("ranking_eligible", True):
                first_sources = item.get("first_sources") or [item.get("source")]
                first_source_value = str(item.get("first_source") or item.get("source") or "نامشخص")
                if first_source_value == "انتشار تقریباً هم‌زمان":
                    first_source_value += " در " + " و ".join(str(source) for source in first_sources)
                first_source = html.escape(first_source_value)
                first_time = format_news_time(item.get("first_published"))
                sources = item.get("coverage_sources") or []
                later_sources = [str(source) for source in sources if source not in first_sources]
                coverage = f" | بعداً: {html.escape(', '.join(later_sources[:3]))}" if later_sources else ""
                source_line = f"اولین انتشار: {first_source}، ساعت {first_time}{coverage}"
            else:
                source_line = f"منبع خبر: {html.escape(str(item.get('source') or 'نامشخص'))} | خبر کشف‌شده از GDELT؛ خارج از رتبه‌بندی سرعت"
            lines.append(
                f"• <b>{html.escape(item.get('importance_label', item.get('level', 'مهم')))} | "
                f"{html.escape(item.get('category', 'کریپتو'))}</b>\n"
                f"{summary}\n"
                f"<i>{source_line}</i>"
                + (f"\n<i>اهمیت برای بازار: {impact}</i>" if impact else "")
            )

    ranking = report.get("news_source_ranking") or []
    compared = int(report.get("news_compared_stories") or 0)
    if ranking and compared:
        lines += ["", "⏱️ <b>رتبه سرعت رسانه‌ها</b>"]
        lines.append(f"مبنای مقایسه: {compared} خبر تکراری در ۴۸ ساعت اخیر")
        for index, item in enumerate(ranking[:3], start=1):
            lead = item.get("avg_lead_minutes")
            lead_text = f" | میانگین جلوتر از رسانه بعدی: {lead:g} دقیقه" if lead is not None else ""
            lines.append(f"{index}. {html.escape(item['source'])}: اولین در {item['first_count']} خبر ({item['first_pct']}%){lead_text}")
    elif report.get("news", {}).get("available"):
        lines += ["", "⏱️ <b>رتبه سرعت رسانه‌ها</b>", "هنوز خبر تکراری کافی برای رتبه‌بندی معتبر جمع نشده است."]

    messages, current = [], ""
    for line in lines:
        candidate = (current + "\n" + line).strip() if current else line
        if len(candidate) > 3800:
            if current:
                messages.append(current)
            current = line[:3700]
        else:
            current = candidate
    if current:
        messages.append(current)
    return messages


def main():
    report = build_report()
    if not send_message(build_messages(report)):
        raise RuntimeError("ارسال گزارش تلگرام ناموفق بود.")


if __name__ == "__main__":
    main()
