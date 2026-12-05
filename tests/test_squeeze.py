import unittest

from squeeze import evaluate_squeeze


class SqueezeAssessmentTests(unittest.TestCase):
    def test_short_squeeze_readiness_needs_multiple_signals(self):
        result = evaluate_squeeze({
            "funding_rate": -0.0002,
            "oi_change_4h_pct": 2.0,
            "spot_buy_share_pct": 58.0,
            "distance_to_resistance_pct": 0.3,
            "volume_ratio_15m": 1.1,
            "breakout_up": False,
        })
        short = result["short_squeeze"]
        self.assertTrue(short["ready"])
        self.assertFalse(short["confirmed"])
        self.assertEqual(short["score"], 4)

    def test_breakout_requires_volume_confirmation(self):
        result = evaluate_squeeze({
            "funding_rate": -0.0002,
            "oi_change_4h_pct": 2.0,
            "spot_buy_share_pct": 58.0,
            "distance_to_resistance_pct": 0.0,
            "volume_ratio_15m": 1.8,
            "breakout_up": True,
        })
        self.assertTrue(result["short_squeeze"]["confirmed"])

    def test_high_positive_funding_does_not_create_bullish_squeeze(self):
        result = evaluate_squeeze({
            "funding_rate": 0.0003,
            "oi_change_4h_pct": 1.5,
            "spot_buy_share_pct": 60.0,
            "distance_to_resistance_pct": 0.2,
            "volume_ratio_15m": 1.4,
        })
        self.assertFalse(result["short_squeeze"]["ready"])

    def test_long_squeeze_setup_uses_opposite_evidence(self):
        result = evaluate_squeeze({
            "funding_rate": 0.0002,
            "oi_change_4h_pct": 2.0,
            "spot_buy_share_pct": 42.0,
            "distance_to_support_pct": 0.3,
            "volume_ratio_15m": 1.4,
            "breakdown_down": False,
        })
        self.assertTrue(result["long_squeeze"]["ready"])
        self.assertFalse(result["long_squeeze"]["confirmed"])

    def test_missing_data_does_not_claim_a_squeeze(self):
        result = evaluate_squeeze({"funding_rate": -0.0002})
        self.assertFalse(result["short_squeeze"]["ready"])
        self.assertEqual(result["evidence_available"], 1)


if __name__ == "__main__":
    unittest.main()
