import time
import threading
import requests

from scanner import scan_tokens, watchlist
from paper_trader import (
    initialise,
    load_positions,
    save_positions,
    open_position,
    get_cooldown_tokens,
    check_daily_loss_limit,
    CONFIG_VERSION,
)
from dump_observer import observer
from helius_analyzer import analyze_onchain_activity
from ws_discovery import ws_discovery
from rejected_tracker import record_rejected_tokens, update_rejected_outcomes
from solana_trailing_strategy import SolanaTrailingStopStrategy
from telegram_notifier import (
    notify_opportunity_found,
    notify_position_opened,
    notify_position_closed,
)

PAIR_URL = "https://api.dexscreener.com/token-pairs/v1/solana/{}"

def to_float(value):
    try:
        number = float(value)
        return number if number >= 0 and number < float("inf") else 0.0
    except (TypeError, ValueError, OverflowError):
        return 0.0
TIMEOUT = 15
SCAN_INTERVAL = 45
POSITION_POLL_INTERVAL = 3    # Fast loop: re-check open positions every 3 s
MAX_OPEN_POSITIONS = 3

# Re-entrant lock so the fast position loop and the main scan cycle never
# race on open_positions.json.
_position_lock = threading.RLock()
LAST_POSITION_LIQUIDITIES = {}

trailing_strategy = SolanaTrailingStopStrategy(
    max_positions=MAX_OPEN_POSITIONS,
    initial_stop_pct=0.20,
    hard_stop_pct=0.25,
    enable_staged_tp=True,
    tp1_fraction=0.40,
    tp2_fraction=0.25,
    tp1_profit_lock_pct=0.15,
    moonbag_trailing_stop_pct=0.15,
)


def monitor_positions(prices):
    """
    Monitors active positions using the Solana Trailing Stop Strategy:
    - Tracks post-activation peaks (ignoring historical ATH).
    - Locks stop trigger at 15% below post-activation peak.
    - Ignores pullbacks < 15%.
    - Executes automated sell via Jito-protected private bundle on >= 15% drop.

    Thread-safe: acquires _position_lock before reading/writing positions.
    """
    with _position_lock:
        positions = load_positions()
        if not positions or not prices:
            return []
        before_state = [
            (p.get("highest_price"), p.get("peak_liquidity_usd"), p.get("stop_trigger_price"))
            for p in positions
        ]
        if LAST_POSITION_LIQUIDITIES:
            exits = trailing_strategy.evaluate_and_update_positions(
                positions,
                prices,
                liquidity_map=LAST_POSITION_LIQUIDITIES,
            )
        else:
            exits = trailing_strategy.evaluate_and_update_positions(positions, prices)
        after_state = [
            (p.get("highest_price"), p.get("peak_liquidity_usd"), p.get("stop_trigger_price"))
            for p in positions
        ]
        if after_state != before_state:
            save_positions(positions)
        if LAST_POSITION_LIQUIDITIES:
            return trailing_strategy.execute_exits(exits, liquidity_map=LAST_POSITION_LIQUIDITIES)
        return trailing_strategy.execute_exits(exits)


def fetch_position_prices(positions):
    """Fetch latest USD prices for every open paper position."""
    prices = {}

    for position in positions:
        token = position["token"]

        try:
            response = requests.get(
                PAIR_URL.format(token),
                timeout=TIMEOUT,
            )
            response.raise_for_status()
            pairs = response.json()

            if not isinstance(pairs, list):
                continue

            valid_pairs = [
                pair for pair in pairs
                if isinstance(pair, dict)
                and pair.get("chainId") == "solana"
            ]

            if not valid_pairs:
                print(f"No current pair data for {token}")
                continue

            pair = max(
                valid_pairs,
                key=lambda item: to_float(
                    (item.get("liquidity") or {}).get("usd")
                ),
            )

            price = pair.get("priceUsd")

            if to_float(price) > 0:
                prices[token] = to_float(price)
                liq = to_float((pair.get("liquidity") or {}).get("usd"))
                if liq > 0:
                    LAST_POSITION_LIQUIDITIES[token] = liq

        except (
            requests.RequestException,
            ValueError,
            TypeError,
        ) as error:
            print(f"Price check failed for {token}: {error}")

    return prices


def _notify_closed_positions(closed):
    """Send Telegram notifications for a list of exit results."""
    for exit_item in closed:
        paper_trade = exit_item.get("paper_trade") or {}
        trade_data = {
            "token": exit_item.get("token_mint", paper_trade.get("token", "")),
            "symbol": exit_item.get("symbol", paper_trade.get("symbol", "")),
            "reason": exit_item.get("reason", paper_trade.get("reason", "EXIT")),
            "entry_price": paper_trade.get("entry_price", 0.0),
            "exit_price": exit_item.get("current_price_usd", paper_trade.get("exit_price", 0.0)),
            "pnl": paper_trade.get("pnl", 0.0),
            "peak_gain_pct": exit_item.get("peak_gain_pct"),
            "balance": paper_trade.get("balance"),
        }
        notify_position_closed(trade_data)


def position_watcher():
    """
    Fast position-monitoring loop — runs in its own daemon thread.

    Polls open positions every POSITION_POLL_INTERVAL seconds (15 s default)
    instead of waiting for the full 60-second scan cycle.  This dramatically
    shrinks the gap-through window on rapid dumps: at worst the bot is 15 s
    late instead of 60 s late when a price blows through a stop level.

    Uses _position_lock to avoid concurrent writes with the main scan thread.
    """
    print(f"[FastPoller] Position watcher started (interval={POSITION_POLL_INTERVAL}s).")
    while True:
        try:
            with _position_lock:
                positions = load_positions()
            if positions:
                prices = fetch_position_prices(positions)
                if prices:
                    closed = monitor_positions(prices)
                    if closed:
                        print(f"[FastPoller] {len(closed)} position(s) exited.")
                        _notify_closed_positions(closed)
        except Exception as exc:
            print(f"[FastPoller] Error: {exc}")
        time.sleep(POSITION_POLL_INTERVAL)


def run_cycle():
    print("\n=== PAPER BOT CYCLE ===")

    # The fast poller already monitors open positions every 15 s.
    # The main cycle still checks once per 60 s for any exits it may have
    # missed and to log the cycle boundary.
    with _position_lock:
        positions = load_positions()

    if positions:
        prices = fetch_position_prices(positions)
        closed = monitor_positions(prices)
        if closed:
            _notify_closed_positions(closed)
        print(f"Positions closed this cycle: {len(closed)}")
    else:
        print("No open paper positions.")

    # Discover tokens and open eligible paper positions only.
    results = scan_tokens()
    positions = load_positions()
    open_tokens = {position["token"] for position in positions}
    cooldown_tokens = get_cooldown_tokens(cooldown_seconds=86400)

    slots = max(0, MAX_OPEN_POSITIONS - len(positions))
    opened = 0
    rejected_for_tracking = []

    daily_limit_hit, daily_pnl, max_daily_loss = check_daily_loss_limit()
    if daily_limit_hit:
        print(f"[RiskGuard] Daily loss limit reached (${daily_pnl:.2f} <= -${max_daily_loss:.2f}). Pausing new entries today.")
        slots = 0

    for item in results:
        if not isinstance(item, dict):
            continue

        if item.get("paper_eligible") is not True:
            reasons = (item.get("risk") or {}).get("risks", []) + (item.get("opportunity") or {}).get("reasons", [])
            rejected_for_tracking.append({**item, "rejection_reasons": reasons})
            continue

        if slots <= 0:
            continue

        token = item.get("address")
        price = item.get("price_usd")

        if not token or token in open_tokens or token in cooldown_tokens:
            continue

        # Helius on-chain participation, dev-sell, and bundled-launch check
        try:
            helius_res = analyze_onchain_activity(
                token,
                rugcheck_report=item.get("rugcheck_report") or (item.get("risk") or {}).get("report"),
            )
            if helius_res.get("available") and not helius_res.get("passed"):
                h_reasons = helius_res.get("reasons") or ["Failed Helius on-chain check"]
                hm = helius_res.get("metrics") or {}
                print(f"[Helius] BLOCKED {token[:12]} ({item.get('symbol', 'TOKEN')}): {'; '.join(h_reasons)}")
                watchlist.mark_rejected(token, "helius_risk", permanent=bool(hm.get("dev_sold")))
                rejected_for_tracking.append({**item, "rejection_reasons": [f"Helius: {r}" for r in h_reasons]})
                continue
            if helius_res.get("available"):
                hm = helius_res.get("metrics") or {}
                print(
                    f"[Helius] PASSED {token[:12]}... makers={hm.get('unique_makers')} "
                    f"top2={hm.get('top2_volume_share_pct')}% dev_sold={hm.get('dev_sold')} "
                    f"max_slot={hm.get('max_same_slot_wallets')}"
                )
        except Exception as exc:
            print(f"[Helius] Evaluation error: {exc}")

        # Predictive Dump Detection Gating: Evaluate candidate risk and actively reject high-risk tokens
        try:
            dump_eval = observer.observe_candidate(
                item,
                rugcheck_data=item.get("rugcheck_report") or (item.get("risk") or {}).get("report"),
                context="PRE_ENTRY",
            )
            rejected, reject_reason = observer.detector.should_reject(dump_eval, rejection_threshold=45.0)
            if rejected:
                print(f"[DumpDetector] BLOCKED entry for {token[:12]} ({item.get('symbol', 'TOKEN')}): {reject_reason}")
                watchlist.mark_rejected(token, "dump_detector_risk")
                rejected_for_tracking.append({**item, "rejection_reasons": [f"DumpDetector: {reject_reason}"]})
                continue
            print(f"[DumpDetector] PASSED {token[:12]}... Risk Score: {dump_eval['risk_score']}/100 ({dump_eval['risk_tier']})")
        except Exception as exc:
            print(f"[DumpDetector] Gating evaluation error: {exc}")

        notify_opportunity_found(item)

        try:
            with _position_lock:
                if item.get("liquidity_usd") is not None:
                    pos = open_position(token, price, liquidity_usd=item.get("liquidity_usd"))
                else:
                    pos = open_position(token, price)
            open_tokens.add(token)
            watchlist.mark_entered(token)
            opened += 1
            slots -= 1
            notify_position_opened(
                token=token,
                symbol=item.get("symbol", "MEME"),
                entry_price=price,
                trade_size_usd=pos.get("trade_size", 0.0) if isinstance(pos, dict) else 0.0,
                market_cap=item.get("market_cap_usd", 0.0),
                liquidity=item.get("liquidity_usd", 0.0),
                pair_url=item.get("pair_url", ""),
            )
        except (ValueError, TypeError) as error:
            print(f"Paper entry skipped for {token}: {error}")

    try:
        watchlist.save()
        if rejected_for_tracking:
            record_rejected_tokens(rejected_for_tracking, config_version=CONFIG_VERSION)
        update_rejected_outcomes(max_checks_per_cycle=5)
    except Exception as exc:
        print(f"[RejectedTracker] Error: {exc}")

    print(f"New paper positions opened this cycle: {opened}")


def main():
    initialise()
    print("Paper bot started. Live trading is disabled.")

    # Launch the fast position watcher as a background daemon thread.
    # It will be killed automatically when the main process exits.
    watcher = threading.Thread(target=position_watcher, daemon=True, name="FastPoller")
    watcher.start()
    ws_discovery.start()

    while True:
        try:
            run_cycle()
        except KeyboardInterrupt:
            print("\nPaper bot stopped.")
            break
        except Exception as error:
            print(f"Cycle error: {error}")

        time.sleep(SCAN_INTERVAL)


if __name__ == "__main__":
    main()
