import json
import os
import threading
import time
from typing import Dict, List, Optional

import requests

PUMPSWAP_AMM_PROGRAM = "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA"
IGNORED_MINTS = {
    "So11111111111111111111111111111111111111112",  # wSOL
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
}


def is_pool_creation_logs(logs: Optional[List[str]]) -> bool:
    """Return True when Solana transaction logs indicate a new pool creation."""
    if not isinstance(logs, list):
        return False
    for line in logs:
        if not isinstance(line, str):
            continue
        lower = line.lower()
        if "instruction: createpool" in lower or "instruction: create_pool" in lower:
            return True
    return False


def extract_mint_from_tx(tx_result: Optional[dict]) -> Optional[str]:
    """Extract the first non-infrastructure token mint from a getTransaction result."""
    if not isinstance(tx_result, dict):
        return None
    meta = tx_result.get("meta") or {}
    for bal in meta.get("postTokenBalances") or []:
        if not isinstance(bal, dict):
            continue
        mint = bal.get("mint")
        if isinstance(mint, str) and mint and mint not in IGNORED_MINTS:
            return mint
    return None


class WSPoolDiscovery:
    """
    Lightweight Helius WebSocket subscriber for PumpSwap pool creations.
    Runs in a daemon thread and buffers newly seen mints for the scanner.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        ttl_seconds: float = 300.0,
        min_tx_lookup_interval: float = 1.5,
    ):
        self.api_key = (api_key if api_key is not None else os.getenv("HELIUS_API_KEY", "")).strip()
        self.ttl_seconds = ttl_seconds
        self.min_tx_lookup_interval = min_tx_lookup_interval
        self._lock = threading.Lock()
        self._seen: Dict[str, float] = {}
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_lookup_ts = 0.0

    def add_mint(self, mint: str, now_ts: Optional[float] = None) -> None:
        if not mint or mint in IGNORED_MINTS:
            return
        ts = float(now_ts if now_ts is not None else time.time())
        with self._lock:
            self._seen[mint] = ts

    def get_recent_tokens(self, now_ts: Optional[float] = None) -> List[dict]:
        """Return unexpired WebSocket-discovered token dicts for scanner ingestion."""
        ts = float(now_ts if now_ts is not None else time.time())
        cutoff = ts - self.ttl_seconds
        with self._lock:
            self._seen = {m: t for m, t in self._seen.items() if t >= cutoff}
            ordered = sorted(self._seen.items(), key=lambda kv: kv[1], reverse=True)
        return [
            {"chainId": "solana", "tokenAddress": mint, "source": "helius_ws"}
            for mint, _ in ordered
        ]

    def _lookup_tx_mint(self, signature: str) -> Optional[str]:
        now = time.time()
        if now - self._last_lookup_ts < self.min_tx_lookup_interval:
            return None
        self._last_lookup_ts = now
        rpc_url = f"https://mainnet.helius-rpc.com/?api-key={self.api_key}"
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getTransaction",
            "params": [
                signature,
                {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0},
            ],
        }
        try:
            resp = requests.post(rpc_url, json=payload, timeout=6)
            resp.raise_for_status()
            data = resp.json()
            return extract_mint_from_tx(data.get("result"))
        except (requests.RequestException, ValueError, TypeError):
            return None

    async def _listen_loop(self) -> None:
        import websockets

        ws_url = f"wss://mainnet.helius-rpc.com/?api-key={self.api_key}"
        backoff = 2.0
        while not self._stop_event.is_set():
            try:
                async with websockets.connect(ws_url, ping_interval=20, ping_timeout=10) as ws:
                    sub_msg = json.dumps({
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "logsSubscribe",
                        "params": [
                            {"mentions": [PUMPSWAP_AMM_PROGRAM]},
                            {"commitment": "confirmed"},
                        ],
                    })
                    await ws.send(sub_msg)
                    print("[HeliusWS] Subscribed to PumpSwap pool creations.")
                    backoff = 2.0
                    while not self._stop_event.is_set():
                        raw = await ws.recv()
                        msg = json.loads(raw)
                        val = ((msg.get("params") or {}).get("result") or {}).get("value") or {}
                        if val.get("err") is not None:
                            continue
                        if not is_pool_creation_logs(val.get("logs")):
                            continue
                        sig = val.get("signature")
                        if sig:
                            mint = self._lookup_tx_mint(sig)
                            if mint:
                                self.add_mint(mint)
                                print(f"[HeliusWS] New PumpSwap pool detected: {mint}")
            except Exception as exc:
                if self._stop_event.is_set():
                    break
                print(f"[HeliusWS] Disconnected ({exc}); reconnecting in {backoff:.0f}s")
                self._stop_event.wait(backoff)
                backoff = min(backoff * 2.0, 60.0)

    def start(self) -> bool:
        """Start the background WebSocket listener if HELIUS_API_KEY is configured."""
        if not self.api_key:
            try:
                from dotenv import load_dotenv
                load_dotenv()
            except Exception:
                pass
            self.api_key = os.getenv("HELIUS_API_KEY", "").strip()
        if not self.api_key:
            print("[HeliusWS] HELIUS_API_KEY not set; WebSocket discovery disabled.")
            return False
        if self._thread and self._thread.is_alive():
            return True

        import asyncio

        def _runner():
            asyncio.run(self._listen_loop())

        self._stop_event.clear()
        self._thread = threading.Thread(target=_runner, name="HeliusWSDiscovery", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop_event.set()


ws_discovery = WSPoolDiscovery()
