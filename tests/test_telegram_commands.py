import unittest

from telegram_commands import build_quick_message


class QuickReportTests(unittest.TestCase):
    def test_quick_report_includes_direction_and_timestamp(self):
        market = {
            "global": {"market_cap_change_24h": 1.2},
            "coins": {"bitcoin": {"price": 65000, "change_24h": 2.0, "change_7d": 4.0}},
            "stablecoins": {"change_7d": 0.5},
            "defi_tvl": {"change_7d": 1.1},
            "fear_greed": {"value": 55, "interpretation": "حالت خنثی"},
            "etf_flows": {"available": True, "assets": {"BTC": {"weekly_usd_m": 120}}},
        }
        technical = {"assets": {"bitcoin": {"score": 30, "signal": "صعودی", "timeframes": {"1d": {}}}}}
        message = build_quick_message(market, technical, "2026-11-29 12:00:00")
        self.assertIn("گزارش سریع بازار", message)
        self.assertIn("2026-11-29 12:00:00", message)
        self.assertIn("بیت‌کوین", message)
        self.assertIn("تمایل صعودی", message)

    def test_quick_report_handles_missing_data(self):
        message = build_quick_message({}, {}, "زمان آزمون")
        self.assertIn("داده کافی نیست", message)
        self.assertIn("زمان آزمون", message)


if __name__ == "__main__":
    unittest.main()
