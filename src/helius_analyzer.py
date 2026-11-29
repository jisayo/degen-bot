import os
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Set
import requests

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

HELIUS_RPC_URL = "https://mainnet.helius-rpc.com/?api-key={api_key}"
HELIUS_TX_URL = "https://api.helius.xyz/v0/addresses/{mint}/transactions?api-key={api_key}&limit=100"
TIMEOUT = 12

MIN_UNIQUE_MAKERS = 20           # Require >= 20 unique feePayers when >= 30 txs observed
MAX_TOP2_WALLET_SHARE_PCT = 50.0 # Reject if top 2 wallets > 50% of token transfer volume
MAX_SAME_SLOT_WALLETS = 6        # Reject if >= 6 distinct wallets swap in the exact same slot


def _fetch_dev_wallets(mint: str, api_key: str, rugcheck_report: Optional[Dict[str, Any]] = None) -> Set[str]:
    """Collect creator / mint authority addresses from RugCheck and Helius DAS getAsset."""
    devs: Set[str] = set()
    if isinstance(rugcheck_report, dict):
        creator = rugcheck_report.get("creator")
        if isinstance(creator, str) and creator:
            devs.add(creator)

    try:
        resp = requests.post(
            HELIUS_RPC_URL.format(api_key=api_key),
            json={
                "jsonrpc": "2.0",
                "id": "1",
                "method": "getAsset",
                "params": {"id": mint},
            },
            timeout=TIMEOUT,
        )
        if resp.status_code == 200:
            res = (resp.json() or {}).get("result") or {}
            for c in res.get("creators") or []:
                if isinstance(c, dict) and c.get("address"):
                    devs.add(c["address"])
            for a in res.get("authorities") or []:
                if isinstance(a, dict) and a.get("address"):
                    devs.add(a["address"])
    except Exception:
        pass

    return devs


def analyze_onchain_activity(
    mint: str,
    rugcheck_report: Optional[Dict[str, Any]] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Use Helius Enhanced Transactions + DAS API to verify:
    1. Sufficient unique makers (>= 20 wallets across recent trades)
    2. Top 2 wallets <= 50% of recent volume (anti-wash-trading)
    3. Dev/creator wallet has not sold/transferred tokens out
    4. No large same-slot bundled wallet cluster (>= 6 wallets in 1 slot)
    """
    key = api_key if api_key is not None else os.getenv("HELIUS_API_KEY", "")
    if not key:
        return {
            "passed": True,
            "available": False,
            "reasons": [],
            "metrics": {},
        }

    try:
        resp = requests.get(
            HELIUS_TX_URL.format(mint=mint, api_key=key),
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        txs = resp.json()
        if not isinstance(txs, list):
            txs = []
    except Exception as exc:
        return {
            "passed": True,
            "available": False,
            "reasons": [],
            "metrics": {"error": str(exc)},
        }

    dev_wallets = _fetch_dev_wallets(mint, key, rugcheck_report=rugcheck_report)

    wallet_volume: Counter = Counter()
    slot_wallets: Dict[int, Set[str]] = defaultdict(set)
    unique_makers: Set[str] = set()
    dev_sold = False
    swap_tx_count = 0

    for tx in txs:
        if not isinstance(tx, dict) or tx.get("transactionError"):
            continue

        fee_payer = tx.get("feePayer")
        slot = tx.get("slot")
        tx_type = tx.get("type", "")

        transfers = [
            t for t in (tx.get("tokenTransfers") or [])
            if isinstance(t, dict) and t.get("mint") == mint
        ]

        if tx_type == "SWAP" or transfers:
            swap_tx_count += 1
            if isinstance(fee_payer, str) and fee_payer:
                unique_makers.add(fee_payer)
                if isinstance(slot, int):
                    slot_wallets[slot].add(fee_payer)

        tx_vol = 0.0
        for tr in transfers:
            amt = float(tr.get("tokenAmount") or 0.0)
            if amt <= 0:
                continue
            tx_vol += amt
            if tr.get("fromUserAccount") in dev_wallets:
                dev_sold = True

        if isinstance(fee_payer, str) and fee_payer and tx_vol > 0:
            wallet_volume[fee_payer] += tx_vol

    total_vol = sum(wallet_volume.values())
    top2_vol = sum(v for _, v in wallet_volume.most_common(2))
    top2_share_pct = (top2_vol / total_vol) * 100.0 if total_vol > 0 else 0.0
    max_same_slot = max((len(ws) for ws in slot_wallets.values()), default=0)

    reasons: List[str] = []

    if swap_tx_count >= 30 and len(unique_makers) < MIN_UNIQUE_MAKERS:
        reasons.append(
            f"Low unique makers: {len(unique_makers)} unique wallets across {swap_tx_count} txs (min: {MIN_UNIQUE_MAKERS})"
        )

    if len(wallet_volume) >= 5 and top2_share_pct > MAX_TOP2_WALLET_SHARE_PCT:
        reasons.append(
            f"Top 2 wallets control {top2_share_pct:.1f}% of recent volume (max: {MAX_TOP2_WALLET_SHARE_PCT:.0f}%)"
        )

    if dev_sold:
        reasons.append("Dev/creator wallet has sold or transferred tokens out")

    if max_same_slot >= MAX_SAME_SLOT_WALLETS:
        reasons.append(
            f"Bundled activity detected: {max_same_slot} distinct wallets in a single slot (max: {MAX_SAME_SLOT_WALLETS})"
        )

    metrics = {
        "txs_analyzed": len(txs),
        "swap_tx_count": swap_tx_count,
        "unique_makers": len(unique_makers),
        "top2_volume_share_pct": round(top2_share_pct, 2),
        "dev_sold": dev_sold,
        "max_same_slot_wallets": max_same_slot,
    }

    return {
        "passed": len(reasons) == 0,
        "available": True,
        "reasons": reasons,
        "metrics": metrics,
    }
