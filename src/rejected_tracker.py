import json
import os
from datetime import datetime, timezone
import requests

REJECTED_LOG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "rejected_tokens.jsonl",
)
DEXSCREENER_PAIR_URL = "https://api.dexscreener.com/token-pairs/v1/solana/{}"
DEDUP_COOLDOWN_SECONDS = 4 * 3600  # Log a rejected token at most once per 4 hours


def _fetch_current_price(token_address: str):
    """Fetch current USD price and liquidity for a Solana token from DexScreener."""
    try:
        resp = requests.get(DEXSCREENER_PAIR_URL.format(token_address), timeout=10)
        resp.raise_for_status()
        pairs = resp.json()
        if not isinstance(pairs, list) or not pairs:
            return None, None
        sol_pairs = [p for p in pairs if isinstance(p, dict) and p.get("chainId") == "solana"]
        if not sol_pairs:
            return None, None
        best = max(
            sol_pairs,
            key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0),
        )
        price = float(best.get("priceUsd") or 0)
        liq = float((best.get("liquidity") or {}).get("usd") or 0)
        return (price if price > 0 else None), liq
    except Exception:
        return None, None


def _load_records(path: str):
    if not os.path.exists(path):
        return []
    records = []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        records.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
    except OSError:
        pass
    return records


def _save_records(path: str, records):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec) + "\n")
    os.replace(tmp, path)


def record_rejected_tokens(rejected_items, config_version: str = "early-breakout-v1", path: str = REJECTED_LOG_PATH):
    """
    Persist newly rejected token snapshots (deduped per 4h window) so we can
    measure their 1h and 4h outcomes later.
    """
    if not rejected_items:
        return 0

    now_dt = datetime.now(timezone.utc)
    now_ts = now_dt.timestamp()
    records = _load_records(path)

    recent_tokens = set()
    for rec in records:
        ts_str = rec.get("rejected_at")
        if not ts_str:
            continue
        try:
            rec_ts = datetime.fromisoformat(ts_str).timestamp()
            if now_ts - rec_ts < DEDUP_COOLDOWN_SECONDS:
                recent_tokens.add(rec.get("token"))
        except ValueError:
            continue

    added = 0
    for item in rejected_items:
        addr = item.get("address")
        price = item.get("price_usd")
        if not addr or not price or price <= 0 or addr in recent_tokens:
            continue

        reasons = item.get("rejection_reasons") or []
        records.append({
            "token": addr,
            "symbol": item.get("symbol", "UNKNOWN"),
            "rejected_at": now_dt.isoformat(),
            "rejected_price_usd": float(price),
            "liquidity_usd": float(item.get("liquidity_usd") or 0),
            "market_cap_usd": float(item.get("market_cap_usd") or 0),
            "sources": item.get("sources", []),
            "rejection_reasons": reasons,
            "primary_reason": reasons[0] if reasons else "unspecified",
            "config_version": config_version,
            "price_1h": None,
            "pct_change_1h": None,
            "checked_1h_at": None,
            "price_4h": None,
            "pct_change_4h": None,
            "checked_4h_at": None,
        })
        recent_tokens.add(addr)
        added += 1

    if added > 0:
        # Keep at most the most recent 2,000 rejected snapshots to bound file size
        _save_records(path, records[-2000:])
    return added


def update_rejected_outcomes(
    price_fetcher=None,
    max_checks_per_cycle: int = 5,
    path: str = REJECTED_LOG_PATH,
):
    """
    Check up to `max_checks_per_cycle` rejected tokens whose +1h or +4h window
    has elapsed and record their actual price outcome.
    """
    records = _load_records(path)
    if not records:
        return 0

    fetcher = price_fetcher or _fetch_current_price
    now_dt = datetime.now(timezone.utc)
    now_ts = now_dt.timestamp()
    checks_done = 0
    updated = False

    for rec in records:
        if checks_done >= max_checks_per_cycle:
            break
        ts_str = rec.get("rejected_at")
        base_price = rec.get("rejected_price_usd")
        if not ts_str or not base_price or base_price <= 0:
            continue
        try:
            age_sec = now_ts - datetime.fromisoformat(ts_str).timestamp()
        except ValueError:
            continue

        need_1h = age_sec >= 3600 and rec.get("checked_1h_at") is None
        need_4h = age_sec >= 4 * 3600 and rec.get("checked_4h_at") is None

        if not need_1h and not need_4h:
            continue

        cur_price, _ = fetcher(rec["token"])
        checks_done += 1
        updated = True

        if cur_price is not None and cur_price > 0:
            pct = round(((cur_price - base_price) / base_price) * 100.0, 2)
        else:
            pct = None

        if need_1h:
            rec["price_1h"] = cur_price
            rec["pct_change_1h"] = pct
            rec["checked_1h_at"] = now_dt.isoformat()
        if need_4h:
            rec["price_4h"] = cur_price
            rec["pct_change_4h"] = pct
            rec["checked_4h_at"] = now_dt.isoformat()

    if updated:
        _save_records(path, records)
    return checks_done
