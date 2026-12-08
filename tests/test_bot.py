import unittest

from datetime import datetime, timezone

from bot import build_messages, format_expiry_details


def sample_report(important_news=None, news_available=False):
    return {
        "market": {
            "global": {},
            "coins": {"bitcoin": {}},
            "stablecoins": None,
            "defi_tvl": None,
            "fear_greed": None,
            "etf_flows": {"available": False},
            "errors": [],
        },
        "direction": "خنثی",
        "confidence": "پایین",
        "factors": [],
        "network": {},
        "technical": {"available": False, "assets": {}},
        "horizon": "داده کافی برای تخمین مدت روند نداریم.",
        "news": {"available": news_available, "items": []},
        "important_news": important_news or [],
    }


class BotReportTests(unittest.TestCase):
    def test_news_section_is_hidden_when_sources_fail(self):
        message = "\\n".join(build_messages(sample_report(news_available=False)))
        self.assertNotIn("خبرهای مهم ۴۸ ساعت اخیر", message)
        self.assertNotIn("دریافت خبر از منابع ناموفق بود", message)

    def test_news_section_is_hidden_when_no_important_news_exists(self):
        message = "\\n".join(build_messages(sample_report(news_available=True)))
        self.assertNotIn("خبرهای مهم ۴۸ ساعت اخیر", message)
        self.assertNotIn("خبر مهمی مطابق معیارها", message)

    def test_important_news_is_shown_as_summary_without_raw_link(self):
        news = [{
            "level": "مهم", "importance_label": "🔴 مهم",
            "category": "اقتصاد کلان", "title": "نمونه خبر مهم درباره نرخ بهره",
            "url": "https://example.com/news", "source": "example.com", "score": 80,
            "summary_fa": "بانک مرکزی از تغییر سیاست نرخ بهره خبر داد.",
            "impact_fa": "می‌تواند بر نقدینگی و دارایی‌های پرریسک اثر بگذارد.",
        }]
        message = "\\n".join(build_messages(sample_report(news, news_available=True)))
        self.assertIn("خبرهای مهم ۴۸ ساعت اخیر", message)
        self.assertIn("بانک مرکزی از تغییر سیاست نرخ بهره خبر داد", message)
        self.assertIn("اثر احتمالی روی بیت‌کوین", message)
        self.assertNotIn("https://example.com/news", message)

    def test_news_explains_bullish_effect_of_etf_inflows(self):
        news = [{
            "category": "کریپتو",
            "title": "Bitcoin ETF sees net inflows",
            "summary_fa": "ورود سرمایه به ETF بیت‌کوین افزایش یافت.",
            "source": "Example",
        }]
        message = "\\n".join(build_messages(sample_report(news, news_available=True)))
        self.assertIn("اثر احتمالی روی", message)
        self.assertIn("🟢 صعودی", message)
        self.assertIn("معنی خبر:", message)

    def test_news_explains_bearish_effect_of_etf_outflows(self):
        news = [{
            "category": "کریپتو",
            "title": "Bitcoin ETF reports net outflows",
            "summary_fa": "خروج سرمایه از ETF بیت‌کوین افزایش یافت.",
            "source": "Example",
        }]
        message = "\\n".join(build_messages(sample_report(news, news_available=True)))
        self.assertIn("اثر احتمالی روی", message)
        self.assertIn("🔴 نزولی", message)

    def test_trading_signal_and_entry_levels_are_always_removed(self):
        report = sample_report()
        report["technical"] = {
            "available": True,
            "assets": {
                "bitcoin": {
                    "name": "بیت‌کوین", "score": 70, "signal": "تمایل صعودی",
                    "timeframes": {
                        "1d": {
                            "signal": "تمایل صعودی", "rsi14": 60.0,
                            "entry_setup": {
                                "entry": 120.0, "stop_loss": 114.0,
                                "take_profit": 132.0, "risk_reward": "1:2",
                            },
                        }
                    },
                }
            },
        }
        message = "\\n".join(build_messages(report))
        self.assertNotIn("موقعیت ورود روزانه", message)
        self.assertNotIn("سیگنال معاملاتی", message)
        self.assertNotIn("حد ضرر:", message)
        self.assertNotIn("هدف:", message)

    def test_missing_technical_data_is_silently_omitted(self):
        report = sample_report()
        report["technical"]["assets"]["bitcoin"] = {
            "timeframes": {}, "errors": ["Binance timeout"]
        }
        message = "\\n".join(build_messages(report))
        self.assertNotIn("تحلیل تکنیکال چندتایم‌فریمی", message)
        self.assertNotIn("داده تکنیکال معتبر", message)
        self.assertNotIn("Binance timeout", message)
        self.assertNotIn("هیچ ستاپ ورود روزانه", message)

    def test_partial_timeframe_data_is_shown_without_consensus(self):
        report = sample_report()
        report["technical"]["assets"]["bitcoin"] = {
            "name": "بیت‌کوین", "score": None,
            "timeframes": {
                "1d": {
                    "signal": "تمایل نزولی", "rsi14": 42.5,
                    "ema20": 65000.0, "macd_histogram": -12.0,
                }
            },
            "errors": ["4h: timeout"],
        }
        message = "\\n".join(build_messages(report))
        self.assertIn("بیت‌کوین | 1d", message)
        self.assertIn("RSI 42.5", message)
        self.assertIn("MACD منفی", message)

    def test_fear_greed_score_is_shown_and_explanation_is_hidden(self):
        report = sample_report()
        report["market"]["fear_greed"] = {"value": 15, "interpretation": "ترس شدید"}
        message = "\\n".join(build_messages(report))
        self.assertIn("15/100", message)
        self.assertIn("ترس شدید", message)
        self.assertNotIn("این بخش فقط حال‌وهوای خریداران", message)

    def test_etf_explanation_and_unavailable_placeholders_are_hidden(self):
        report = sample_report()
        message = "\\n".join(build_messages(report))
        self.assertNotIn("ورود پول یعنی تقاضای بیشتر", message)
        self.assertNotIn("داده ETF دریافت نشد", message)
        self.assertNotIn("داده معتبر در دسترس نیست", message)

    def test_expiry_details_show_date_24h_am_pm_and_countdown(self):
        now = datetime(2026, 11, 30, 7, 30, tzinfo=timezone.utc)
        details = format_expiry_details("2026-11-30T20:00:00+00:00", now=now)
        self.assertEqual(details["date"], "2026-11-30")
        self.assertEqual(details["clock_24h"], "23:30")
        self.assertEqual(details["clock_ampm"], "11:30 PM")
        self.assertEqual(details["countdown"], "12 ساعت و 30 دقیقه دیگر")

    def test_options_expiry_section_is_shown_when_data_exists(self):
        report = sample_report()
        report["options_expiry"] = {
            "available": True, "oi_expiring_24h_pct": 18.5,
            "expiry_risk": "متوسط", "total_oi_usd": 2500000000,
            "oi_expiring_24h_usd": 460000000,
            "assets": {
                "BTC": [{
                    "expiry_date": "2026-11-27", "hours_to_expiry": 8,
                    "total_oi": 120.0, "oi_usd": 8400000,
                    "call_oi": 70.0, "put_oi": 50.0,
                    "put_call_ratio": 0.714,
                    "top_strikes": [{"strike": "80000", "oi": 60.0}],
                }],
                "ETH": [],
            },
        }
        message = "\\n".join(build_messages(report))
        self.assertIn("سررسید آپشن‌ها", message)
        self.assertIn("18.5%", message)
        self.assertIn("📅", message)
        self.assertIn("🕒", message)
        self.assertIn("⏳", message)
        self.assertNotIn("تاریخ سررسید:", message)
        self.assertNotIn("ساعت تهران:", message)
        self.assertNotIn("زمان باقی‌مانده:", message)
        self.assertNotIn("بالاتر از 1.30", message)
        self.assertNotIn("پایین‌تر از 0.75", message)
        self.assertIn("OI حجم:", message)
        self.assertIn("Put/Call: <b>🟢 0.71</b>", message)
        self.assertIn("2026-11-27", message)
        self.assertNotIn("برداشت:", message)
        self.assertNotIn("بزرگ‌ترین Strikeها", message)

    def test_derivatives_report_is_compact_and_plain_language(self):
        report = sample_report()
        report["derivatives"] = {
            "available": True,
            "assets": {
                "BTC": {
                    "available": True, "oi_change_4h_pct": 2.4,
                    "funding_rate": -0.0005, "spot_buy_share_pct": 55.0,
                    "distance_to_resistance_pct": 0.3, "volume_ratio_15m": 1.1,
                },
                "ETH": {
                    "available": True, "oi_change_4h_pct": -1.2,
                    "funding_rate": 0.00001, "spot_buy_share_pct": 49.0,
                    "distance_to_resistance_pct": 1.0, "distance_to_support_pct": 1.0,
                    "volume_ratio_15m": 0.27,
                },
                "ADA": {
                    "available": True, "oi_change_4h_pct": 1.4,
                    "funding_rate": 0.0004, "spot_buy_share_pct": 45.0,
                    "distance_to_support_pct": 0.3, "volume_ratio_15m": 1.4,
                },
            },
        }
        message = "\\n".join(build_messages(report))
        self.assertIn("وضعیت خریدوفروش و آمادگی حرکت", message)
        self.assertIn("بیت‌کوین", message)
        self.assertIn("🟢 خریداران قوی‌ترند", message)
        self.assertIn("اتریوم", message)
        self.assertIn("🟡 قدرت خریداران و فروشندگان تقریباً برابر است", message)
        self.assertIn("کاردانو", message)
        self.assertIn("🔴 فروشندگان قوی‌ترند", message)
        self.assertIn("آمادگی حرکت شارپ:", message)
        self.assertNotIn("Funding:", message)
        self.assertNotIn("OI چهار ساعت:", message)
        self.assertNotIn("سهم خرید آخرین معاملات اسپات:", message)
        self.assertNotIn("مقاومت:", message)
        self.assertNotIn("حجم کندل ۱۵ دقیقه‌ای", message)
        self.assertNotIn("امتیازها شمارش نشانه‌ها", message)

    def test_generic_trading_disclaimer_is_removed(self):
        message = "\\n".join(build_messages(sample_report()))
        self.assertNotIn("توصیه خریدوفروش", message)


if __name__ == "__main__":
    unittest.main()
