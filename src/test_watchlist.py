import os
import tempfile
import unittest

from watchlist import (
    STAGE_DISCOVERED,
    STAGE_ENTERED,
    STAGE_ENTRY_READY,
    STAGE_EXPIRED,
    STAGE_MOMENTUM_BUILDING,
    STAGE_REJECTED,
    STAGE_SCREENING,
    STAGE_WATCHING,
    TokenWatchlist,
)


class TestTokenWatchlist(unittest.TestCase):
    def test_lifecycle_progression_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "watchlist.json")
            wl = TokenWatchlist(path=path)
            t0 = 1_000_000.0

            rec, is_new = wl.upsert_discovery(
                "MINT1", symbol="ALPHA", sources=["gecko_new_pools"], age_minutes=12.0, now_ts=t0
            )
            self.assertTrue(is_new)
            self.assertEqual(rec["stage"], STAGE_DISCOVERED)

            # Duplicate discovery should not create a duplicate or bump additions
            _, is_new_dup = wl.upsert_discovery(
                "MINT1", sources=["ds_profiles"], age_minutes=13.0, now_ts=t0 + 30
            )
            self.assertFalse(is_new_dup)
            self.assertEqual(wl.get("MINT1")["source_count"], 2)

            # First observation -> WATCHING
            wl.record_observation(
                "MINT1",
                {"price": 1.0, "liquidity": 25000, "volume_5m": 1000, "buys_5m": 10, "sells_5m": 4, "opp_score": 52},
                now_ts=t0 + 60,
            )
            self.assertEqual(wl.get("MINT1")["stage"], STAGE_WATCHING)

            # Second improving observation -> MOMENTUM_BUILDING
            wl.record_observation(
                "MINT1",
                {"price": 1.08, "liquidity": 26500, "volume_5m": 1800, "buys_5m": 16, "sells_5m": 5, "opp_score": 68},
                now_ts=t0 + 120,
            )
            self.assertEqual(wl.get("MINT1")["stage"], STAGE_MOMENTUM_BUILDING)

            deltas = wl.compute_momentum_deltas("MINT1")
            self.assertEqual(deltas["volume_5m_growth_pct"], 80.0)
            self.assertEqual(deltas["buyer_growth_pct"], 60.0)
            self.assertTrue(deltas["is_accelerating"])

            # Entry ready -> Entered
            wl.record_observation(
                "MINT1",
                {"price": 1.12, "liquidity": 27000, "volume_5m": 2200, "buys_5m": 20, "sells_5m": 6, "opp_score": 74},
                target_stage=STAGE_ENTRY_READY,
                now_ts=t0 + 180,
            )
            self.assertEqual(wl.get("MINT1")["stage"], STAGE_ENTRY_READY)

            wl.mark_entered("MINT1", now_ts=t0 + 200)
            self.assertEqual(wl.get("MINT1")["stage"], STAGE_ENTERED)
            self.assertFalse(wl.can_observe("MINT1", now_ts=t0 + 250))

            wl.save()
            wl2 = TokenWatchlist(path=path)
            self.assertEqual(wl2.get("MINT1")["stage"], STAGE_ENTERED)
            stats = wl2.get_lifecycle_stats()
            self.assertEqual(stats["lifecycle"]["additions"], 1)
            self.assertEqual(stats["lifecycle"]["entered"], 1)

    def test_rejection_cooldown_and_reobservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            wl = TokenWatchlist(path=os.path.join(tmp, "watchlist.json"))
            t0 = 2_000_000.0
            wl.upsert_discovery("MINT2", symbol="BETA", sources=["ds_boosts"], now_ts=t0)
            wl.mark_rejected("MINT2", "weak momentum", cooldown_seconds=600, now_ts=t0 + 10)
            self.assertEqual(wl.get("MINT2")["stage"], STAGE_REJECTED)
            self.assertFalse(wl.can_observe("MINT2", now_ts=t0 + 300))
            self.assertTrue(wl.can_observe("MINT2", now_ts=t0 + 620))

            rec, reobserved = wl.upsert_discovery("MINT2", sources=["gecko_trending"], now_ts=t0 + 620)
            self.assertTrue(reobserved)
            self.assertEqual(rec["stage"], STAGE_SCREENING)

    def test_permanent_reject_and_expiry(self):
        with tempfile.TemporaryDirectory() as tmp:
            wl = TokenWatchlist(path=os.path.join(tmp, "watchlist.json"))
            t0 = 3_000_000.0
            wl.upsert_discovery("RUG1", now_ts=t0)
            wl.mark_rejected("RUG1", "dev sold", permanent=True, now_ts=t0 + 10)
            self.assertFalse(wl.can_observe("RUG1", now_ts=t0 + 100_000))

            wl.upsert_discovery("STALE1", age_minutes=40, now_ts=t0)
            expired = wl.expire_stale(now_ts=t0 + 5000, max_idle_seconds=1800)
            self.assertEqual(expired, 1)
            self.assertEqual(wl.get("STALE1")["stage"], STAGE_EXPIRED)


if __name__ == "__main__":
    unittest.main()
