import json
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from market_history import MarketHistoryTracker
from opportunity_scorer import score_opportunity
from solana_trailing_strategy import SolanaTrailingStopStrategy
from watchlist import TokenWatchlist, STAGE_ENTRY_READY

DEFAULT_DATASET_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "results",
    "launch_data",
    "tracked_observations.jsonl",
)


def _to_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    if val is None:
        return default
    try:
        f = float(val)
        return f if f == f else default
    except (TypeError, ValueError):
        return default


def _parse_iso_ts(raw: str) -> float:
    return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()


def load_chronological_observations(path: str = DEFAULT_DATASET_PATH) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not os.path.exists(path):
        return rows
    with open(path, "r") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            ts_str = rec.get("observed_at")
            created_str = rec.get("created_at")
            pool = rec.get("pool_address")
            price = _to_float(rec.get("price_usd"))
            liq = _to_float(rec.get("reserve_usd"), 0.0)
            if not ts_str or not pool or not price or price <= 0:
                continue
            ts = _parse_iso_ts(ts_str)
            age_min = None
            if created_str:
                try:
                    age_min = max(0.0, (ts - _parse_iso_ts(created_str)) / 60.0)
                except Exception:
                    age_min = None
            mc = _to_float(rec.get("market_cap_usd")) or _to_float(rec.get("fdv_usd"), 0.0)
            pc = rec.get("price_change_percentage") or {}
            txns = rec.get("transactions") or {}
            vols = rec.get("volume_usd") or {}
            h1 = txns.get("h1") or {}
            m5 = txns.get("m5") or {}

            rows.append({
                "ts": ts,
                "pool": pool,
                "name": rec.get("name", pool[:8]),
                "age_minutes": age_min,
                "price": price,
                "liquidity": liq or 0.0,
                "market_cap": mc or 0.0,
                "price_change_1h": _to_float(pc.get("h1")),
                "price_change_m5": _to_float(pc.get("m5")),
                "buys_1h": int(_to_float(h1.get("buys"), 0) or 0),
                "sells_1h": int(_to_float(h1.get("sells"), 0) or 0),
                "buys_5m": int(_to_float(m5.get("buys"), 0) or 0),
                "sells_5m": int(_to_float(m5.get("sells"), 0) or 0),
                "volume_1h": _to_float(vols.get("h1"), 0.0) or 0.0,
                "volume_5m": _to_float(vols.get("m5"), 0.0) or 0.0,
            })

    rows.sort(key=lambda r: r["ts"])
    return rows


def run_comparative_backtest(
    observations: List[Dict[str, Any]],
    mode: str = "early_momentum",
    initial_capital: float = 50.0,
    position_size_usd: float = 4.17,
    max_positions: int = 3,
    fee_pct_per_side: float = 0.005,
) -> Dict[str, Any]:
    """
    Simulate strictly chronological execution (no lookahead) on historical pool observations.
    mode:
      - 'early_momentum': new TokenWatchlist + Early Momentum primary + 25% hard stop + 15% LP drop exit
      - 'pullback_baseline': legacy 10-35% pullback prerequisite + 30% hard stop
    """
    hist = MarketHistoryTracker(path="")
    wl = TokenWatchlist(path="")
    strategy = SolanaTrailingStopStrategy(
        max_positions=max_positions,
        initial_stop_pct=0.20,
        hard_stop_pct=0.25 if mode == "early_momentum" else 0.30,
        enable_staged_tp=True,
    )

    balance = initial_capital
    peak_equity = initial_capital
    max_drawdown_pct = 0.0
    open_positions: Dict[str, Dict[str, Any]] = {}
    cooldown_until: Dict[str, float] = {}
    closed_trades: List[Dict[str, Any]] = []

    for row in observations:
        ts = row["ts"]
        pool = row["pool"]
        price = row["price"]
        liq = row["liquidity"]

        # 1. Update any open position if this observation matches it
        if pool in open_positions:
            pos = open_positions[pool]
            pos["mfe_pct"] = max(pos["mfe_pct"], ((price - pos["actual_entry_price"]) / pos["actual_entry_price"]) * 100.0)
            pos["mae_pct"] = min(pos["mae_pct"], ((price - pos["actual_entry_price"]) / pos["actual_entry_price"]) * 100.0)

            exits = strategy.evaluate_and_update_positions(
                [pos],
                {pool: price},
                liquidity_map={pool: liq} if (mode == "early_momentum" and liq > 0) else None,
            )
            for ex in exits:
                qty = float(ex["quantity"])
                if qty <= 0:
                    continue
                # Realistic slippage scales with trade_size / pool_liquidity
                slip_pct = min(0.05, max(0.002, (qty * ex["current_price"]) / max(liq, 1000.0) * 0.5))
                exec_price = ex["current_price"] * (1.0 - slip_pct)
                proceeds = qty * exec_price
                fee = proceeds * fee_pct_per_side
                cost_basis = qty * pos["actual_entry_price"]
                pnl = (proceeds - fee) - cost_basis
                balance += (proceeds - fee)
                pos["quantity"] = max(0.0, float(pos["quantity"]) - qty)
                pos["realized_pnl"] += pnl

                if not ex.get("is_partial") or pos["quantity"] <= 1e-9:
                    closed_trades.append({
                        "pool": pool,
                        "entry_ts": pos["entry_ts"],
                        "exit_ts": ts,
                        "hold_min": round((ts - pos["entry_ts"]) / 60.0, 2),
                        "pnl": round(pos["realized_pnl"], 4),
                        "mfe_pct": round(pos["mfe_pct"], 2),
                        "mae_pct": round(pos["mae_pct"], 2),
                        "reason": ex["reason"],
                    })
                    del open_positions[pool]
                    cooldown_until[pool] = ts + 86400.0
                    break

        # Track equity drawdown
        equity = balance + sum(float(p["quantity"]) * p["highest_price"] * 0.95 for p in open_positions.values())
        peak_equity = max(peak_equity, equity)
        if peak_equity > 0:
            dd = ((peak_equity - equity) / peak_equity) * 100.0
            max_drawdown_pct = max(max_drawdown_pct, dd)

        # 2. Evaluate new entry if slot available & not in cooldown
        if len(open_positions) >= max_positions or pool in open_positions:
            continue
        if ts < cooldown_until.get(pool, 0.0):
            continue
        if row["age_minutes"] is None or not (3.0 <= row["age_minutes"] <= 360.0):
            continue
        if liq < 20000.0 or row["market_cap"] < 75000.0:
            continue

        hist.record_snapshot(pool, price, liq, now_ts=ts)
        hist_ok, _, hist_metrics = hist.evaluate_candidate(pool, price, liq, min_liquidity_floor=20000.0, now_ts=ts)
        if not hist_ok:
            continue

        if mode == "pullback_baseline":
            dd_30m = hist_metrics.get("drawdown_from_30m_high_pct")
            if dd_30m is None or dd_30m < 10.0:
                continue
            setup_type = "pullback_continuation"
            wl_deltas = {}
        else:
            wl.upsert_discovery(pool, symbol=row["name"], sources=["historical"], age_minutes=row["age_minutes"], now_ts=ts)
            wl_deltas = wl.compute_momentum_deltas(pool)
            setup_type = hist_metrics.get("setup_type", "early_momentum")

        opp = score_opportunity({
            "liquidity_usd": liq,
            "market_cap_usd": row["market_cap"],
            "volume_1h": row["volume_1h"],
            "volume_5m": row["volume_5m"],
            "buys_1h": row["buys_1h"],
            "sells_1h": row["sells_1h"],
            "price_change_1h": row["price_change_1h"],
            "price_change_m5": row["price_change_m5"],
            "buys_5m": row["buys_5m"],
            "sells_5m": row["sells_5m"],
            "age_minutes": row["age_minutes"],
            "setup_type": setup_type,
            "watchlist_deltas": wl_deltas,
        })

        if mode == "early_momentum":
            wl.record_observation(
                pool,
                {
                    "symbol": row["name"],
                    "age_minutes": row["age_minutes"],
                    "price": price,
                    "liquidity": liq,
                    "market_cap": row["market_cap"],
                    "volume_5m": row["volume_5m"],
                    "volume_1h": row["volume_1h"],
                    "buys_5m": row["buys_5m"],
                    "sells_5m": row["sells_5m"],
                    "opp_score": opp["opportunity_score"],
                },
                target_stage=STAGE_ENTRY_READY if opp["eligible_for_paper_trading"] else None,
                now_ts=ts,
            )

        if not opp["eligible_for_paper_trading"]:
            continue
        if balance < position_size_usd:
            continue

        # Realistic entry slippage + fee
        entry_slip = min(0.05, max(0.002, position_size_usd / max(liq, 1000.0) * 0.5))
        entry_price = price * (1.0 + entry_slip)
        entry_fee = position_size_usd * fee_pct_per_side
        net_invested = position_size_usd - entry_fee
        qty = net_invested / entry_price
        balance -= position_size_usd

        open_positions[pool] = {
            "token": pool,
            "entry_ts": ts,
            "entry_price": price,
            "actual_entry_price": entry_price,
            "highest_price": entry_price,
            "entry_liquidity_usd": liq,
            "quantity": qty,
            "original_quantity": qty,
            "realized_pnl": -entry_fee,
            "mfe_pct": 0.0,
            "mae_pct": 0.0,
        }
        if mode == "early_momentum":
            wl.mark_entered(pool, now_ts=ts)

    wins = [t for t in closed_trades if t["pnl"] > 0]
    losses = [t for t in closed_trades if t["pnl"] <= 0]
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = abs(sum(t["pnl"] for t in losses))
    net_pnl = sum(t["pnl"] for t in closed_trades)
    n_trades = len(closed_trades)

    return {
        "mode": mode,
        "observations": len(observations),
        "closed_trades": n_trades,
        "still_open": len(open_positions),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": round((len(wins) / n_trades) * 100.0, 2) if n_trades else 0.0,
        "net_pnl_usd": round(net_pnl, 4),
        "expectancy_usd": round(net_pnl / n_trades, 4) if n_trades else 0.0,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else (float("inf") if gross_win > 0 else 0.0),
        "avg_win_usd": round(gross_win / len(wins), 4) if wins else 0.0,
        "avg_loss_usd": round(-gross_loss / len(losses), 4) if losses else 0.0,
        "max_drawdown_pct": round(max_drawdown_pct, 2),
        "ending_balance_usd": round(balance, 4),
    }


if __name__ == "__main__":
    obs = load_chronological_observations()
    print(f"Loaded {len(obs)} chronological observations.")
    for m in ("pullback_baseline", "early_momentum"):
        res = run_comparative_backtest(obs, mode=m)
        print(json.dumps(res, indent=2))
