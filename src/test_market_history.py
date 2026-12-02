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

    def test_liquidity_below_floor_in_last_30m_is_rejected_only_after_drop(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracker = MarketHistoryTracker(path=os.path.join(tmp, "hist.json"))
            t0 = 1_000_000.0
            # Growing past the $20k floor ($18k -> $22k) should not be penalized
            tracker.record_snapshot("TOK_GROW", 1.00, 18000.0, now_ts=t0)
            tracker.record_snapshot("TOK_GROW", 1.05, 22000.0, now_ts=t0 + 120)

            passed_grow, reasons_grow, _ = tracker.evaluate_candidate(
                "TOK_GROW", current_price=1.05, current_liquidity=22000.0, now_ts=t0 + 120
            )
            self.assertTrue(passed_grow, f"Expected pass, got reasons: {reasons_grow}")

            # Dropping below $20k after previously being >= $20k must be rejected
            tracker.record_snapshot("TOK_DROP", 1.00, 25000.0, now_ts=t0)
            tracker.record_snapshot("TOK_DROP", 0.98, 18000.0, now_ts=t0 + 60)
            tracker.record_snapshot("TOK_DROP", 1.02, 22000.0, now_ts=t0 + 120)

            passed_drop, reasons_drop, _ = tracker.evaluate_candidate(
                "TOK_DROP", current_price=1.02, current_liquidity=22000.0, now_ts=t0 + 120
            )
            self.assertFalse(passed_drop)
            self.assertTrue(any("dropped below $20,000 floor" in r for r in reasons_drop))

    def test_early_momentum_near_high_passes_without_pullback_requirement(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracker = MarketHistoryTracker(path=os.path.join(tmp, "hist.json"))
            t0 = 1_000_000.0
            tracker.record_snapshot("TOK", 1.00, 25000.0, now_ts=t0)
            tracker.record_snapshot("TOK", 1.30, 25500.0, now_ts=t0 + 120)
            tracker.record_snapshot("TOK", 1.45, 26000.0, now_ts=t0 + 240)

            passed, reasons, metrics = tracker.evaluate_candidate(
                "TOK", current_price=1.45, current_liquidity=26000.0, now_ts=t0 + 240
            )
            self.assertTrue(passed, f"Expected pass, got reasons: {reasons}")
            self.assertEqual(metrics["setup_type"], "early_momentum")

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
