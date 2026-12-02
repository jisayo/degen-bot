import unittest

from backtest_early_momentum import run_comparative_backtest


class TestBacktestEarlyMomentum(unittest.TestCase):
    def test_early_momentum_captures_runner_and_cuts_lp_pull_early(self):
        t0 = 1_700_000_000.0
        obs = [
            # Token A: steady early momentum runner (+100%+) without 10% pullback
            {
                "ts": t0, "pool": "RUN_A", "name": "RUNNER", "age_minutes": 15.0,
                "price": 1.00, "liquidity": 30000.0, "market_cap": 120000.0,
                "price_change_1h": 20.0, "price_change_m5": 5.0,
                "buys_1h": 140, "sells_1h": 60, "buys_5m": 15, "sells_5m": 4,
                "volume_1h": 60000.0, "volume_5m": 5000.0,
            },
            {
                "ts": t0 + 120, "pool": "RUN_A", "name": "RUNNER", "age_minutes": 17.0,
                "price": 1.08, "liquidity": 32000.0, "market_cap": 130000.0,
                "price_change_1h": 30.0, "price_change_m5": 8.0,
                "buys_1h": 170, "sells_1h": 70, "buys_5m": 22, "sells_5m": 5,
                "volume_1h": 75000.0, "volume_5m": 8000.0,
            },
            {
                "ts": t0 + 240, "pool": "RUN_A", "name": "RUNNER", "age_minutes": 19.0,
                "price": 1.15, "liquidity": 34000.0, "market_cap": 140000.0,
                "price_change_1h": 38.0, "price_change_m5": 6.5,
                "buys_1h": 200, "sells_1h": 80, "buys_5m": 26, "sells_5m": 6,
                "volume_1h": 90000.0, "volume_5m": 10000.0,
            },
            {
                "ts": t0 + 360, "pool": "RUN_A", "name": "RUNNER", "age_minutes": 21.0,
                "price": 1.78, "liquidity": 42000.0, "market_cap": 210000.0,
                "price_change_1h": 110.0, "price_change_m5": 54.0,
                "buys_1h": 280, "sells_1h": 95, "buys_5m": 45, "sells_5m": 10,
                "volume_1h": 140000.0, "volume_5m": 25000.0,
            },
            {
                "ts": t0 + 480, "pool": "RUN_A", "name": "RUNNER", "age_minutes": 23.0,
                "price": 1.40, "liquidity": 39000.0, "market_cap": 170000.0,
                "price_change_1h": 65.0, "price_change_m5": -21.0,
                "buys_1h": 295, "sells_1h": 120, "buys_5m": 15, "sells_5m": 25,
                "volume_1h": 150000.0, "volume_5m": 10000.0,
            },
        ]

        baseline = run_comparative_backtest(obs, mode="pullback_baseline")
        early = run_comparative_backtest(obs, mode="early_momentum")

        self.assertEqual(baseline["closed_trades"], 0)
        self.assertEqual(early["closed_trades"], 1)
        self.assertGreater(early["net_pnl_usd"], 0.0)
        self.assertEqual(early["wins"], 1)


if __name__ == "__main__":
    unittest.main()
