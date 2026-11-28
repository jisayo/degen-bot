import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from rejected_tracker import record_rejected_tokens, update_rejected_outcomes


class TestRejectedTracker(unittest.TestCase):

    def test_record_rejected_tokens_deduplicates_within_4h(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "rejected.jsonl")
            items = [
                {
                    "address": "MINT_1",
                    "symbol": "TOK1",
                    "price_usd": 0.001,
                    "liquidity_usd": 15000,
                    "market_cap_usd": 50000,
                    "rejection_reasons": ["Liquidity ($15,000.00) below minimum of $20,000.00"],
                }
            ]
            added_1 = record_rejected_tokens(items, config_version="test-v1", path=path)
            added_2 = record_rejected_tokens(items, config_version="test-v1", path=path)

            self.assertEqual(added_1, 1)
            self.assertEqual(added_2, 0)

    def test_update_rejected_outcomes_records_1h_and_4h_changes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "rejected.jsonl")
            five_hours_ago = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
            rec = {
                "token": "MINT_OLD",
                "symbol": "OLD",
                "rejected_at": five_hours_ago,
                "rejected_price_usd": 0.001,
                "liquidity_usd": 25000,
                "market_cap_usd": 80000,
                "rejection_reasons": ["Last 5-minute candle is red (-5.0%)"],
                "primary_reason": "Last 5-minute candle is red (-5.0%)",
                "config_version": "test-v1",
                "price_1h": None,
                "pct_change_1h": None,
                "checked_1h_at": None,
                "price_4h": None,
                "pct_change_4h": None,
                "checked_4h_at": None,
            }
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")

            checks = update_rejected_outcomes(
                price_fetcher=lambda _addr: (0.0015, 30000.0),
                max_checks_per_cycle=5,
                path=path,
            )
            self.assertEqual(checks, 1)

            with open(path, "r", encoding="utf-8") as fh:
                updated = json.loads(fh.readline())

            self.assertEqual(updated["price_1h"], 0.0015)
            self.assertEqual(updated["pct_change_1h"], 50.0)
            self.assertEqual(updated["price_4h"], 0.0015)
            self.assertEqual(updated["pct_change_4h"], 50.0)


if __name__ == "__main__":
    unittest.main()
