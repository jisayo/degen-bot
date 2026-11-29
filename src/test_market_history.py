import tempfile
import os
import unittest

from market_history import MarketHistoryTracker


class TestMarketHistoryTracker(unittest.TestCase):

    def test_liquidity_drop_over_10_pct_in_15m_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracker = MarketHistoryTracker(path=os.path.join(tmp, "hist.json"))
            t0 = 1_000_000.0
            tracker.record_snapshot("TOK", 1.00, 30000.0, now_ts=t0)
            tracker.record_snapshot("TOK", 0.90, 26000.0, now_ts=t0 + 300)

            passed, reasons, metrics = tracker.evaluate_candidate(
                "TOK", current_price=0.85, current_liquidity=26000.0, now_ts=t0 + 300
            )
            self.assertFalse(passed)
            self.assertTrue(any("Liquidity fell" in r for r in reasons))
            self.assertLess(metrics["liq_change_15m_pct"], -10.0)

    def test_liquidity_below_floor_in_last_30m_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracker = MarketHistoryTracker(path=os.path.join(tmp, "hist.json"))
            t0 = 1_000_000.0
            tracker.record_snapshot("TOK", 1.00, 18000.0, now_ts=t0)
            tracker.record_snapshot("TOK", 1.05, 22000.0, now_ts=t0 + 120)

            passed, reasons, _ = tracker.evaluate_candidate(
                "TOK", current_price=1.05, current_liquidity=22000.0, now_ts=t0 + 120
            )
            self.assertFalse(passed)
            self.assertTrue(any("dropped below $20,000 floor" in r for r in reasons))

    def test_buying_within_10_pct_of_30m_high_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracker = MarketHistoryTracker(path=os.path.join(tmp, "hist.json"))
            t0 = 1_000_000.0
            tracker.record_snapshot("TOK", 1.00, 25000.0, now_ts=t0)
            tracker.record_snapshot("TOK", 1.50, 25000.0, now_ts=t0 + 120)
            tracker.record_snapshot("TOK", 1.45, 25000.0, now_ts=t0 + 240)

            passed, reasons, _ = tracker.evaluate_candidate(
                "TOK", current_price=1.45, current_liquidity=25000.0, now_ts=t0 + 240
            )
            self.assertFalse(passed)
            self.assertTrue(any("within 10% of 30m high" in r for r in reasons))

    def test_lower_low_is_rejected_and_higher_low_pullback_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracker = MarketHistoryTracker(path=os.path.join(tmp, "hist.json"))
            t0 = 1_000_000.0
            # Earlier swing: low 1.00, high 1.60
            tracker.record_snapshot("TOK", 1.00, 25000.0, now_ts=t0)
            tracker.record_snapshot("TOK", 1.60, 25000.0, now_ts=t0 + 120)
            # 10 min later: pullback holds higher low at 1.25 (21.9% below 1.60 high)
            tracker.record_snapshot("TOK", 1.25, 25500.0, now_ts=t0 + 600)

            passed, reasons, _ = tracker.evaluate_candidate(
                "TOK", current_price=1.25, current_liquidity=25500.0, now_ts=t0 + 600
            )
            self.assertTrue(passed, f"Expected pass, got reasons: {reasons}")

            # Now test breaking below earlier low ($0.90 < $1.00) -> rejected
            tracker.record_snapshot("TOK", 0.90, 25500.0, now_ts=t0 + 660)
            passed_ll, reasons_ll, _ = tracker.evaluate_candidate(
                "TOK", current_price=0.90, current_liquidity=25500.0, now_ts=t0 + 660
            )
            self.assertFalse(passed_ll)
            self.assertTrue(any("lower lows" in r for r in reasons_ll))

    def test_pullback_deeper_than_35_pct_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracker = MarketHistoryTracker(path=os.path.join(tmp, "hist.json"))
            t0 = 1_000_000.0
            tracker.record_snapshot("TOK", 1.00, 25000.0, now_ts=t0)
            tracker.record_snapshot("TOK", 2.00, 25000.0, now_ts=t0 + 120)
            tracker.record_snapshot("TOK", 1.15, 25000.0, now_ts=t0 + 240)  # -42.5% from 2.00

            passed, reasons, _ = tracker.evaluate_candidate(
                "TOK", current_price=1.15, current_liquidity=25000.0, now_ts=t0 + 240
            )
            self.assertFalse(passed)
            self.assertTrue(any("Pullback too deep" in r for r in reasons))


if __name__ == "__main__":
    unittest.main()
