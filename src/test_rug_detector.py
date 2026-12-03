import unittest
from unittest.mock import patch

from rug_detector import check_rug_risk


TOKEN = {
    "address": "So11111111111111111111111111111111111111112",
    "liquidity_usd": 20000,
    "volume_1h": 50000,
    "buys_1h": 100,
    "sells_1h": 80,
}


class TestRugDetector(unittest.TestCase):

    @patch("rug_detector.get_rugcheck_report", return_value={"rugged": False})
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": 1, "risks": []
    })
    def test_low_risk_can_pass(self, *_):
        result = check_rug_risk(TOKEN)
        self.assertTrue(result["trade_allowed"])

    @patch("rug_detector.get_rugcheck_report", return_value={"rugged": False})
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": 58, "risks": []
    })
    def test_score_58_blocks_trade(self, *_):
        result = check_rug_risk(TOKEN)
        self.assertEqual(result["risk_score"], 58)
        self.assertFalse(result["trade_allowed"])

    @patch("rug_detector.get_rugcheck_report", return_value={"rugged": True})
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": 1, "risks": []
    })
    def test_rugged_token_blocked(self, *_):
        result = check_rug_risk(TOKEN)
        self.assertEqual(result["risk_score"], 100)
        self.assertFalse(result["trade_allowed"])

    @patch("rug_detector.get_rugcheck_report", side_effect=ConnectionError())
    def test_api_failure_blocks(self, *_):
        result = check_rug_risk(TOKEN)
        self.assertFalse(result["trade_allowed"])

    @patch("rug_detector.get_rugcheck_report", return_value={})
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": None, "risks": []
    })
    def test_missing_score_blocks(self, *_):
        result = check_rug_risk(TOKEN)
        self.assertFalse(result["trade_allowed"])

    @patch("rug_detector.get_rugcheck_report", return_value={"rugged": False})
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": 1, "risks": []
    })
    def test_low_liquidity_alone_does_not_block(self, *_):
        token = {**TOKEN, "liquidity_usd": 100}
        result = check_rug_risk(token)
        self.assertTrue(result["trade_allowed"])
        self.assertLess(result["risk_score"], 30)

    @patch("rug_detector.get_rugcheck_report", return_value={"rugged": False})
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": 1, "risks": []
    })
    def test_negative_liquidity_blocks(self, *_):
        token = {**TOKEN, "liquidity_usd": -1}
        result = check_rug_risk(token)
        self.assertFalse(result["trade_allowed"])

    @patch("rug_detector.get_rugcheck_report", return_value={"rugged": False})
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": 1, "risks": []
    })
    def test_zero_liquidity_blocks(self, *_):
        token = {**TOKEN, "liquidity_usd": 0}
        result = check_rug_risk(token)
        self.assertFalse(result["trade_allowed"])

    @patch("rug_detector.get_rugcheck_report", return_value={"rugged": False})
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": 1, "risks": []
    })
    def test_missing_market_data_blocks(self, *_):
        token = {**TOKEN}
        del token["volume_1h"]
        result = check_rug_risk(token)
        self.assertFalse(result["trade_allowed"])

    @patch("rug_detector.get_rugcheck_report", return_value={
        "rugged": False,
        "topHolders": [
            {"address": "WHALE_WALLET", "pct": 85.0, "isPool": False},
        ],
    })
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": 1, "risks": []
    })
    def test_concentrated_top_holder_supply_blocks_trade(self, *_):
        result = check_rug_risk(TOKEN)
        self.assertFalse(result["trade_allowed"])
        self.assertGreaterEqual(result["risk_score"], 60)
        self.assertTrue(any("Single holder owns" in r for r in result["risks"]))

    @patch("rug_detector.get_rugcheck_report", return_value={
        "rugged": False,
        "topHolders": [
            {"address": "WHALE_11", "pct": 11.0, "isPool": False},
        ],
    })
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": 1, "risks": []
    })
    def test_single_holder_11_percent_blocks_trade(self, *_):
        result = check_rug_risk(TOKEN)
        self.assertFalse(result["trade_allowed"])
        self.assertGreaterEqual(result["risk_score"], 75)
        self.assertTrue(any("Single holder owns 11.0%" in r for r in result["risks"]))

    @patch("rug_detector.get_rugcheck_report", return_value={
        "rugged": False,
        "topHolders": [
            {"address": "HOLDER_10_5", "pct": 10.5, "isPool": False},
        ],
    })
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": 1, "risks": []
    })
    def test_single_holder_below_11_percent_can_pass(self, *_):
        result = check_rug_risk(TOKEN)
        self.assertTrue(result["trade_allowed"])
        self.assertLess(result["risk_score"], 30)

    @patch("rug_detector.get_rugcheck_report", return_value={
        "rugged": False,
        "mintAuthority": "SOME_MINT_AUTH_PUBKEY",
        "freezeAuthority": None,
    })
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": 1, "risks": []
    })
    def test_unrevoked_mint_authority_blocks_trade(self, *_):
        result = check_rug_risk(TOKEN)
        self.assertFalse(result["trade_allowed"])
        self.assertGreaterEqual(result["risk_score"], 80)
        self.assertTrue(any("Mint authority" in r for r in result["risks"]))

    @patch("rug_detector.get_rugcheck_report", return_value={
        "rugged": False,
        "mintAuthority": None,
        "freezeAuthority": "SOME_FREEZE_AUTH_PUBKEY",
    })
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": 1, "risks": []
    })
    def test_unrevoked_freeze_authority_blocks_trade(self, *_):
        result = check_rug_risk(TOKEN)
        self.assertFalse(result["trade_allowed"])
        self.assertGreaterEqual(result["risk_score"], 80)
        self.assertTrue(any("Freeze authority" in r for r in result["risks"]))

    @patch("rug_detector.get_rugcheck_report", return_value={
        "rugged": False,
        "topHolders": [
            {"address": f"H_{i}", "pct": 4.0, "isPool": False} for i in range(10)
        ],
    })
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": 1, "risks": []
    })
    def test_top10_holders_above_35_pct_blocks_trade(self, *_):
        # 10 holders * 4.0% = 40.0% > 35.0%
        result = check_rug_risk(TOKEN)
        self.assertFalse(result["trade_allowed"])
        self.assertGreaterEqual(result["risk_score"], 70)
        self.assertTrue(any("Top 10 holders" in r for r in result["risks"]))

    @patch("rug_detector.get_rugcheck_report", return_value={
        "rugged": False,
        "graphInsidersDetected": True,
    })
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": 1, "risks": []
    })
    def test_insider_bundle_network_blocks_trade(self, *_):
        result = check_rug_risk(TOKEN)
        self.assertFalse(result["trade_allowed"])
        self.assertGreaterEqual(result["risk_score"], 75)
        self.assertTrue(any("Insider" in r for r in result["risks"]))

    @patch("rug_detector.get_rugcheck_report", return_value={
        "rugged": False,
        "markets": [{"lp": {"lpLockedPct": 10.0}}],
    })
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": 1, "risks": []
    })
    def test_unlocked_lp_blocks_trade(self, *_):
        result = check_rug_risk(TOKEN)
        self.assertFalse(result["trade_allowed"])
        self.assertGreaterEqual(result["risk_score"], 75)
        self.assertTrue(any("LP not sufficiently locked" in r for r in result["risks"]))

    @patch("rug_detector.get_rugcheck_report", return_value={
        "rugged": False,
        "markets": [{"lp": {"lpLockedPct": 99.5}}],
    })
    @patch("rug_detector.summarise_risk", return_value={
        "risk_score": 1, "risks": []
    })
    def test_locked_lp_allows_trade(self, *_):
        result = check_rug_risk(TOKEN)
        self.assertTrue(result["trade_allowed"])
        self.assertEqual(result["risk_level"], "LOW")


if __name__ == "__main__":
    unittest.main()
