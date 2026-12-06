import unittest
from unittest.mock import patch, MagicMock

from solana_trailing_strategy import SolanaTrailingStopStrategy, calculate_solana_trailing_exit
from jito_executor import JitoBundleExecutor, DEFAULT_SLIPPAGE_TOLERANCE


class TestSolanaTrailingStopStrategy(unittest.TestCase):

    def setUp(self):
        self.strategy = SolanaTrailingStopStrategy(
            max_positions=3,
            trailing_stop_pct=0.15,
            slippage_tolerance=0.15,
        )

    def test_max_three_simultaneous_positions_limit(self):
        self.assertEqual(self.strategy.max_positions, 3)

    def test_ignore_historical_ath_starts_from_activation_entry(self):
        # Token had historical ATH of $10.00 before our entry at $1.00
        position = {
            "token": "TEST_TOKEN",
            "entry_price": 1.00,
            "actual_entry_price": 1.01,
            "highest_price": 1.01,  # Post-activation peak initialized to entry
            "quantity": 100.0,
        }
        live_prices = {"TEST_TOKEN": 1.05}

        exits = self.strategy.evaluate_and_update_positions([position], live_prices)

        # Peak is updated to $1.05 (NOT historical $10.00)
        self.assertEqual(position["highest_price"], 1.05)
        # Stop trigger is locked at 15% below $1.05 = $0.8925
        self.assertAlmostEqual(position["stop_trigger_price"], 1.05 * 0.85, places=4)
        # No exit triggered
        self.assertEqual(len(exits), 0)

    def test_stop_trigger_moves_upward_with_new_highs(self):
        position = {
            "token": "TEST_TOKEN",
            "entry_price": 1.00,
            "actual_entry_price": 1.00,
            "highest_price": 1.00,
            "quantity": 100.0,
        }

        # Price rises to $1.20
        self.strategy.evaluate_and_update_positions([position], {"TEST_TOKEN": 1.20})
        self.assertAlmostEqual(position["highest_price"], 1.20)
        self.assertAlmostEqual(position["stop_trigger_price"], 1.20 * 0.85, places=4)  # $1.02

        # Price hits new high of $2.00
        self.strategy.evaluate_and_update_positions([position], {"TEST_TOKEN": 2.00})
        self.assertAlmostEqual(position["highest_price"], 2.00)
        self.assertAlmostEqual(position["stop_trigger_price"], 2.00 * 0.85, places=4)  # $1.70

    def test_ignores_pullbacks_smaller_than_15_percent(self):
        position = {
            "token": "TEST_TOKEN",
            "entry_price": 1.00,
            "actual_entry_price": 1.00,
            "highest_price": 2.00,  # Peak is $2.00, stop trigger is $1.70
            "quantity": 100.0,
        }

        # Pullback to $1.80 (10% drop, smaller than 15%)
        exits = self.strategy.evaluate_and_update_positions([position], {"TEST_TOKEN": 1.80})
        self.assertEqual(len(exits), 0)
        self.assertEqual(position["highest_price"], 2.00)  # Peak remains $2.00

        # Pullback to $1.72 (14% drop, still smaller than 15%)
        exits = self.strategy.evaluate_and_update_positions([position], {"TEST_TOKEN": 1.72})
        self.assertEqual(len(exits), 0)

    def test_triggers_exit_when_price_drops_15_percent_from_peak(self):
        position = {
            "token": "TEST_TOKEN",
            "entry_price": 1.00,
            "actual_entry_price": 1.00,
            "highest_price": 2.00,  # Peak is $2.00, stop trigger is $1.70
            "quantity": 100.0,
        }

        # Price drops to $1.69 (15.5% drop from peak of $2.00)
        exits = self.strategy.evaluate_and_update_positions([position], {"TEST_TOKEN": 1.69})

        self.assertEqual(len(exits), 1)
        exit_event = exits[0]
        self.assertEqual(exit_event["token"], "TEST_TOKEN")
        self.assertEqual(exit_event["current_price"], 1.69)
        self.assertEqual(exit_event["post_activation_peak"], 2.00)
        self.assertIn("Trailing stop triggered", exit_event["reason"])

    def test_jito_protected_bundle_execution_with_15_percent_slippage(self):
        executor = JitoBundleExecutor(slippage_tolerance=0.15)
        self.assertEqual(executor.slippage_tolerance, 0.15)

        res = executor.execute_trailing_stop_sell(
            token_mint="MINT_XYZ",
            token_amount=1000.0,
            current_price_usd=1.70,
            post_activation_peak_usd=2.00,
        )

        self.assertTrue(res["success"])
        details = res["details"]
        self.assertEqual(details["slippage_tolerance_pct"], 15.0)
        self.assertEqual(details["mev_protection"], "JITO_PRIVATE_BUNDLE (Mempool Bypassed)")
        self.assertAlmostEqual(details["expected_proceeds_usd"], 1700.0)
        # Min proceeds accounts for 15% slippage = $1,700 * 0.85 = $1,445.00
        self.assertAlmostEqual(details["min_guaranteed_proceeds_usd"], 1445.0)

    @patch("requests.get")
    def test_fetch_live_dexscreener_prices(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.json.return_value = [{
            "chainId": "solana",
            "priceUsd": "0.045",
            "liquidity": {"usd": "15000"},
        }]
        mock_resp.raise_for_status = MagicMock()
        mock_get.return_value = mock_resp

        prices = self.strategy.fetch_live_dexscreener_prices(["TOKEN_XYZ"])
        self.assertEqual(prices.get("TOKEN_XYZ"), 0.045)

    def test_calculate_solana_trailing_exit_stop_loss(self):
        candles = [
            [100, 1.00, 1.05, 0.95, 1.00, 5000],
            [101, 1.00, 1.02, 0.84, 0.90, 5000],
        ]
        t, price, reason, peak = calculate_solana_trailing_exit(candles, 1.00, 0.15)
        self.assertEqual(t, 101)
        self.assertAlmostEqual(price, 0.85)
        self.assertEqual(reason, "STOP_LOSS")
        self.assertEqual(peak, 1.00)

    def test_calculate_solana_trailing_exit_trailing_stop(self):
        candles = [
            [100, 1.00, 1.05, 0.95, 1.00, 5000],
            [101, 1.00, 2.00, 0.98, 1.90, 5000],  # Peak moves to 2.00, stop moves to 1.70
            [102, 1.90, 1.95, 1.68, 1.70, 5000],  # Low hits 1.68 <= 1.70 -> triggers trailing stop
        ]
        t, price, reason, peak = calculate_solana_trailing_exit(candles, 1.00, 0.15)
        self.assertEqual(t, 102)
        self.assertAlmostEqual(price, 1.70)
        self.assertEqual(reason, "TRAILING_TAKE_PROFIT")
        self.assertEqual(peak, 2.00)

    def test_calculate_solana_trailing_exit_gap_down(self):
        candles = [
            [100, 1.00, 1.05, 0.95, 1.00, 5000],
            [101, 0.80, 0.85, 0.75, 0.82, 5000],  # Open is 0.80 <= 0.85
        ]
        t, price, reason, peak = calculate_solana_trailing_exit(candles, 1.00, 0.15)
        self.assertEqual(t, 101)
        self.assertEqual(price, 0.80)
        self.assertEqual(reason, "GAP_STOP_LOSS")

    def test_staged_take_profit_tp1_and_tp2(self):
        strategy = SolanaTrailingStopStrategy(enable_staged_tp=True)
        position = {
            "token": "RUNNER_TOKEN",
            "entry_price": 1.00,
            "actual_entry_price": 1.00,
            "highest_price": 1.00,
            "quantity": 100.0,
            "original_quantity": 100.0,
            "first_take_profit_done": False,
            "second_take_profit_done": False,
        }

        # Price reaches +50% ($1.50) -> sells 50%, locks fixed break-even floor ($1.00)
        exits_tp1 = strategy.evaluate_and_update_positions([position], {"RUNNER_TOKEN": 1.50})
        self.assertEqual(len(exits_tp1), 1)
        self.assertTrue(exits_tp1[0]["is_partial"])
        self.assertEqual(exits_tp1[0]["quantity"], 50.0)
        self.assertIn("Take Profit 1 (+50%)", exits_tp1[0]["reason"])
        self.assertTrue(position["first_take_profit_done"])
        self.assertGreaterEqual(position["stop_trigger_price"], 1.00)

        # Price reaches +100% ($2.00) -> sells 25%, leaving 25% moonbag
        exits_tp2 = strategy.evaluate_and_update_positions([position], {"RUNNER_TOKEN": 2.00})
        self.assertEqual(len(exits_tp2), 1)
        self.assertTrue(exits_tp2[0]["is_partial"])
        self.assertEqual(exits_tp2[0]["quantity"], 25.0)
        self.assertIn("Take Profit 2 (+100%)", exits_tp2[0]["reason"])
        self.assertTrue(position["second_take_profit_done"])

    def test_fixed_30_percent_hard_stop_floor(self):
        strategy = SolanaTrailingStopStrategy(
            initial_stop_pct=0.40,
            hard_stop_pct=0.30,
        )
        position = {
            "token": "HARD_STOP_TOKEN",
            "entry_price": 1.00,
            "actual_entry_price": 1.00,
            "highest_price": 1.00,
            "quantity": 100.0,
            "original_quantity": 100.0,
            "first_take_profit_done": False,
            "second_take_profit_done": False,
        }

        # -25% drop ($0.75) is above the 30% hard floor -> still open
        exits_25 = strategy.evaluate_and_update_positions([position], {"HARD_STOP_TOKEN": 0.75})
        self.assertEqual(len(exits_25), 0)
        self.assertAlmostEqual(position["stop_trigger_price"], 0.70, places=4)

        # -31% drop ($0.69) breaches the 30% hard stop floor -> exit triggered
        exits_31 = strategy.evaluate_and_update_positions([position], {"HARD_STOP_TOKEN": 0.69})
        self.assertEqual(len(exits_31), 1)
        self.assertFalse(exits_31[0]["is_partial"])

    def test_initial_stop_buffer_absorbs_entry_noise(self):
        strategy = SolanaTrailingStopStrategy(initial_stop_pct=0.25)
        position = {
            "token": "VOLATILE_TOKEN",
            "entry_price": 1.00,
            "actual_entry_price": 1.00,
            "highest_price": 1.00,
            "quantity": 100.0,
            "original_quantity": 100.0,
            "first_take_profit_done": False,
            "second_take_profit_done": False,
        }

        # -18% drop from entry ($0.82) is absorbed by 25% buffer (no exit!)
        exits_18 = strategy.evaluate_and_update_positions([position], {"VOLATILE_TOKEN": 0.82})
        self.assertEqual(len(exits_18), 0)

        # -26% drop from entry ($0.74) triggers initial stop loss
        exits_26 = strategy.evaluate_and_update_positions([position], {"VOLATILE_TOKEN": 0.74})
        self.assertEqual(len(exits_26), 1)
        self.assertIn("Initial stop loss triggered", exits_26[0]["reason"])

    def test_liquidity_deterioration_triggers_early_exit(self):
        strategy = SolanaTrailingStopStrategy(initial_stop_pct=0.20, hard_stop_pct=0.25)
        position = {
            "token": "LP_PULL",
            "entry_price": 1.00,
            "actual_entry_price": 1.00,
            "highest_price": 1.00,
            "entry_liquidity_usd": 50000.0,
            "quantity": 100.0,
            "original_quantity": 100.0,
            "first_take_profit_done": False,
            "second_take_profit_done": False,
        }
        # Price only down 5%, but liquidity dropped 18% ($50k -> $41k)
        exits = strategy.evaluate_and_update_positions(
            [position],
            {"LP_PULL": 0.95},
            liquidity_map={"LP_PULL": 41000.0},
        )
        self.assertEqual(len(exits), 1)
        self.assertFalse(exits[0]["is_partial"])
        self.assertIn("Liquidity deterioration exit", exits[0]["reason"])

    def test_liquidity_deterioration_tracks_peak_liquidity_after_pump(self):
        strategy = SolanaTrailingStopStrategy(initial_stop_pct=0.20, hard_stop_pct=0.25)
        position = {
            "token": "LP_PEAK_DRAIN",
            "entry_price": 1.00,
            "actual_entry_price": 1.00,
            "highest_price": 1.00,
            "entry_liquidity_usd": 40000.0,
            "quantity": 100.0,
            "original_quantity": 100.0,
            "first_take_profit_done": True,
            "second_take_profit_done": True,
        }
        # Liquidity grows to $70k while price pumps
        exits_up = strategy.evaluate_and_update_positions(
            [position], {"LP_PEAK_DRAIN": 2.00}, liquidity_map={"LP_PEAK_DRAIN": 70000.0}
        )
        self.assertEqual(len(exits_up), 0)
        self.assertEqual(position["peak_liquidity_usd"], 70000.0)

        # Liquidity drops 21% from $70k peak to $55k (still above $40k entry!) -> exits early
        exits_drain = strategy.evaluate_and_update_positions(
            [position], {"LP_PEAK_DRAIN": 1.85}, liquidity_map={"LP_PEAK_DRAIN": 55000.0}
        )
        self.assertEqual(len(exits_drain), 1)
        self.assertIn("Liquidity deterioration exit", exits_drain[0]["reason"])

    def test_post_tp2_tightens_moonbag_trailing_stop_and_profit_floor(self):
        strategy = SolanaTrailingStopStrategy(
            initial_stop_pct=0.20,
            hard_stop_pct=0.25,
            tp1_profit_lock_pct=0.15,
            moonbag_trailing_stop_pct=0.10,
        )
        position = {
            "token": "MOONBAG_LOCK",
            "entry_price": 1.00,
            "actual_entry_price": 1.00,
            "highest_price": 2.00,
            "quantity": 15.0,
            "original_quantity": 100.0,
            "first_take_profit_done": True,
            "second_take_profit_done": True,
        }
        # Peak $2.00 with 10% moonbag trail -> stop trigger $1.80 (triggers at $1.78!)
        exits = strategy.evaluate_and_update_positions([position], {"MOONBAG_LOCK": 1.78})
        self.assertEqual(len(exits), 1)
        self.assertAlmostEqual(position["stop_trigger_price"], 1.80, places=4)
        self.assertIn("Trailing stop triggered", exits[0]["reason"])

    def test_pre_tp1_25_pct_gain_locks_10_pct_floor(self):
        strategy = SolanaTrailingStopStrategy(initial_stop_pct=0.20, hard_stop_pct=0.25)
        position = {
            "token": "PRE_TP1_LOCK",
            "entry_price": 1.00,
            "actual_entry_price": 1.00,
            "highest_price": 1.25,
            "quantity": 10.0,
        }
        # Reached +25% ($1.25) -> 15% trail would be $1.0625, but +10% floor raises stop to $1.10
        exits_hold = strategy.evaluate_and_update_positions([position], {"PRE_TP1_LOCK": 1.12})
        self.assertEqual(len(exits_hold), 0)
        self.assertAlmostEqual(position["stop_trigger_price"], 1.10, places=4)

        exits_hit = strategy.evaluate_and_update_positions([position], {"PRE_TP1_LOCK": 1.09})
        self.assertEqual(len(exits_hit), 1)
        self.assertIn("Trailing stop triggered", exits_hit[0]["reason"])

    def test_13_pct_peak_lp_pullback_holds_while_15_pct_initial_lp_drop_exits(self):
        strategy = SolanaTrailingStopStrategy()
        position = {
            "token": "LP_20_15",
            "entry_price": 1.00,
            "actual_entry_price": 1.00,
            "highest_price": 1.15,
            "entry_liquidity_usd": 40000.0,
            "peak_liquidity_usd": 46000.0,
            "quantity": 10.0,
        }
        # -13% from $46k peak = $40,020 (still above $40k entry and < 20% peak drop) -> HOLD
        exits_hold = strategy.evaluate_and_update_positions(
            [position], {"LP_20_15": 1.05}, liquidity_map={"LP_20_15": 40020.0}
        )
        self.assertEqual(len(exits_hold), 0)

        # -15.5% from $40k initial entry = $33,800 -> EXIT
        exits_init = strategy.evaluate_and_update_positions(
            [position], {"LP_20_15": 1.02}, liquidity_map={"LP_20_15": 33800.0}
        )
        self.assertEqual(len(exits_init), 1)
        self.assertIn("from entry", exits_init[0]["reason"])


if __name__ == "__main__":
    unittest.main()
