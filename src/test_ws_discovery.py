import time
import unittest

from ws_discovery import (
    WSPoolDiscovery,
    extract_mint_from_tx,
    is_pool_creation_logs,
)


class TestWSDiscovery(unittest.TestCase):
    def test_is_pool_creation_logs_matches_create_pool(self):
        self.assertTrue(
            is_pool_creation_logs([
                "Program pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA invoke [1]",
                "Program log: Instruction: CreatePool",
            ])
        )
        self.assertFalse(
            is_pool_creation_logs([
                "Program pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA invoke [1]",
                "Program log: Instruction: Buy",
            ])
        )

    def test_extract_mint_from_tx_skips_wsol_and_usdc(self):
        tx_res = {
            "meta": {
                "postTokenBalances": [
                    {"mint": "So11111111111111111111111111111111111111112"},
                    {"mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"},
                    {"mint": "NEW_PUMP_MINT_123"},
                ]
            }
        }
        self.assertEqual(extract_mint_from_tx(tx_res), "NEW_PUMP_MINT_123")
        self.assertIsNone(extract_mint_from_tx({"meta": {"postTokenBalances": []}}))

    def test_recent_tokens_ttl_and_ordering(self):
        disc = WSPoolDiscovery(api_key="", ttl_seconds=60.0)
        t0 = 1000.0
        disc.add_mint("OLD_MINT", now_ts=t0 - 70.0)
        disc.add_mint("MINT_A", now_ts=t0 - 10.0)
        disc.add_mint("MINT_B", now_ts=t0 - 2.0)

        tokens = disc.get_recent_tokens(now_ts=t0)
        self.assertEqual([t["tokenAddress"] for t in tokens], ["MINT_B", "MINT_A"])
        self.assertEqual(tokens[0]["source"], "helius_ws")


if __name__ == "__main__":
    unittest.main()
