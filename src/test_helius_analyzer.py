import unittest
from unittest.mock import Mock, patch

from helius_analyzer import analyze_onchain_activity


class TestHeliusAnalyzer(unittest.TestCase):

    def test_skips_gracefully_without_api_key(self):
        res = analyze_onchain_activity("MINT_1", api_key="")
        self.assertTrue(res["passed"])
        self.assertFalse(res["available"])

    @patch("helius_analyzer.requests.post")
    @patch("helius_analyzer.requests.get")
    def test_healthy_distributed_activity_passes(self, mock_get, mock_post):
        mock_post.return_value = Mock(
            status_code=200,
            json=Mock(return_value={"result": {"creators": [{"address": "DEV_WALLET"}]}}),
        )
        txs = [
            {
                "type": "SWAP",
                "feePayer": f"WALLET_{i}",
                "slot": 100 + i,
                "tokenTransfers": [
                    {
                        "mint": "MINT_1",
                        "fromUserAccount": "POOL_ADDR",
                        "toUserAccount": f"WALLET_{i}",
                        "tokenAmount": 100.0,
                    }
                ],
            }
            for i in range(30)
        ]
        mock_get.return_value = Mock(status_code=200, json=Mock(return_value=txs))

        res = analyze_onchain_activity("MINT_1", api_key="test_key")
        self.assertTrue(res["passed"], res["reasons"])
        self.assertEqual(res["metrics"]["unique_makers"], 30)
        self.assertFalse(res["metrics"]["dev_sold"])

    @patch("helius_analyzer.requests.post")
    @patch("helius_analyzer.requests.get")
    def test_blocks_dev_sell_wash_concentration_and_bundles(self, mock_get, mock_post):
        mock_post.return_value = Mock(
            status_code=200,
            json=Mock(return_value={"result": {"creators": [{"address": "DEV_WALLET"}]}}),
        )
        txs = [
            # 6 wallets in same slot + dev sell + 2 whales dominating volume
            {
                "type": "SWAP",
                "feePayer": "WHALE_1",
                "slot": 500,
                "tokenTransfers": [
                    {"mint": "MINT_1", "fromUserAccount": "DEV_WALLET", "toUserAccount": "WHALE_1", "tokenAmount": 5000.0}
                ],
            },
            {
                "type": "SWAP",
                "feePayer": "WHALE_2",
                "slot": 500,
                "tokenTransfers": [
                    {"mint": "MINT_1", "fromUserAccount": "POOL", "toUserAccount": "WHALE_2", "tokenAmount": 4000.0}
                ],
            },
        ] + [
            {
                "type": "SWAP",
                "feePayer": f"BUNDLED_{i}",
                "slot": 500,
                "tokenTransfers": [
                    {"mint": "MINT_1", "fromUserAccount": "POOL", "toUserAccount": f"BUNDLED_{i}", "tokenAmount": 10.0}
                ],
            }
            for i in range(4)
        ]
        mock_get.return_value = Mock(status_code=200, json=Mock(return_value=txs))

        res = analyze_onchain_activity("MINT_1", api_key="test_key")
        self.assertFalse(res["passed"])
        self.assertTrue(res["metrics"]["dev_sold"])
        self.assertTrue(any("Top 2 wallets" in r for r in res["reasons"]))
        self.assertTrue(any("Dev/creator wallet" in r for r in res["reasons"]))
        self.assertTrue(any("Bundled activity" in r for r in res["reasons"]))


if __name__ == "__main__":
    unittest.main()
