import json
import os
import time
from typing import Dict, List, Optional, Tuple

HISTORY_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "market_history.json",
)
WINDOW_SECONDS = 30 * 60  # 30-minute rolling window
LIQUIDITY_15M_SECONDS = 15 * 60


class MarketHistoryTracker:
    """
    Maintains a rolling 30-minute price and liquidity snapshot history per token
    across scan cycles so the bot can evaluate:
    - Liquidity stability (no >10% drop in 15m, never below $20k floor in 30m)
    - Distance from 30m high (avoid buying within 10% of recent high)
    - Higher-low / non-new-low structure
    """

    def __init__(self, path: str = HISTORY_PATH, window_seconds: int = WINDOW_SECONDS):
        self.path = path
        self.window_seconds = window_seconds
        self._data: Dict[str, List[Dict[str, float]]] = self._load()

    def _load(self) -> Dict[str, List[Dict[str, float]]]:
        if not self.path or not os.path.exists(self.path):
            return {}
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            return raw if isinstance(raw, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def save(self) -> None:
        if not self.path:
            return
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def record_snapshot(
        self,
        token: str,
        price_usd: float,
        liquidity_usd: float,
        now_ts: Optional[float] = None,
    ) -> None:
        ts = float(now_ts if now_ts is not None else time.time())
        cutoff = ts - self.window_seconds
        series = [
            pt for pt in self._data.get(token, [])
            if pt.get("ts", 0) >= cutoff
        ]
        series.append({
            "ts": ts,
            "price": float(price_usd),
            "liq": float(liquidity_usd),
        })
        self._data[token] = series

        # Prune stale tokens that haven't been seen within the 30m window
        stale = [
            k for k, v in self._data.items()
            if not v or v[-1].get("ts", 0) < cutoff
        ]
        for k in stale:
            del self._data[k]

    def evaluate_candidate(
        self,
        token: str,
        current_price: float,
        current_liquidity: float,
        min_liquidity_floor: float = 20000.0,
        now_ts: Optional[float] = None,
    ) -> Tuple[bool, List[str], Dict[str, Optional[float]]]:
        """
        Evaluate liquidity trend and 30m price-action structure.
        Returns (passed, reasons, metrics).
        """
        ts = float(now_ts if now_ts is not None else time.time())
        cutoff_30m = ts - self.window_seconds
        cutoff_15m = ts - LIQUIDITY_15M_SECONDS
        cutoff_5m = ts - 5 * 60

        series = [
            pt for pt in self._data.get(token, [])
            if pt.get("ts", 0) >= cutoff_30m
        ]

        reasons: List[str] = []
        metrics: Dict[str, Optional[float]] = {
            "high_30m": None,
            "low_30m": None,
            "drawdown_from_30m_high_pct": None,
            "min_liq_30m": None,
            "liq_change_15m_pct": None,
            "snapshots_30m": float(len(series)),
            "setup_type": "early_momentum",
        }

        if not series:
            return True, reasons, metrics

        prices_30m = [pt["price"] for pt in series if pt.get("price", 0) > 0]
        liqs_30m = [pt["liq"] for pt in series if pt.get("liq", 0) >= 0]

        if liqs_30m:
            min_liq_30m = min(liqs_30m)
            metrics["min_liq_30m"] = round(min_liq_30m, 2)
            # Only flag a floor breach if liquidity is currently below the floor,
            # or if it was previously >= floor and then dropped below it.
            # Pools that simply grew from <$20k up to >=$20k should not be penalized.
            saw_above_floor = False
            dropped_below_floor = current_liquidity < min_liquidity_floor
            for liq_val in liqs_30m:
                if liq_val >= min_liquidity_floor:
                    saw_above_floor = True
                elif saw_above_floor:
                    dropped_below_floor = True
                    break
            if dropped_below_floor:
                reasons.append(
                    f"Liquidity dropped below ${min_liquidity_floor:,.0f} floor in last 30m (min: ${min_liq_30m:,.2f})"
                )

        # Check 15m liquidity trend (did liquidity fall >10% over last 15m?)
        recent_15m = [pt for pt in series if pt.get("ts", 0) >= cutoff_15m and pt.get("liq", 0) > 0]
        if len(recent_15m) >= 2:
            earlier_liq = recent_15m[0]["liq"]
            liq_change_pct = ((current_liquidity - earlier_liq) / earlier_liq) * 100.0
            metrics["liq_change_15m_pct"] = round(liq_change_pct, 2)
            if liq_change_pct < -10.0:
                reasons.append(
                    f"Liquidity fell {liq_change_pct:.1f}% over the last 15 minutes (max drop: -10%)"
                )

        # Price action checks once we have >= 3 snapshots
        if len(prices_30m) >= 3 and current_price > 0:
            high_30m = max(prices_30m)
            low_30m = min(prices_30m)
            metrics["high_30m"] = high_30m
            metrics["low_30m"] = low_30m

            drawdown_pct = ((high_30m - current_price) / high_30m) * 100.0
            metrics["drawdown_from_30m_high_pct"] = round(drawdown_pct, 2)

            # Primary strategy is Early Momentum (no 10-35% pullback prerequisite).
            # Pullback continuation is tagged as a secondary setup; >35% drawdown is rejected as dumping.
            if drawdown_pct > 35.0:
                reasons.append(
                    f"Pullback too deep ({drawdown_pct:.1f}% below 30m high; max: 35%) — likely dumping"
                )
            elif drawdown_pct >= 10.0:
                metrics["setup_type"] = "pullback_continuation"
            else:
                metrics["setup_type"] = "early_momentum"

            # 2. Don't buy while making lower lows in last 5m vs earlier 30m low
            prices_5m = [pt["price"] for pt in series if pt.get("ts", 0) >= cutoff_5m and pt.get("price", 0) > 0]
            earlier_prices = [pt["price"] for pt in series if pt.get("ts", 0) < cutoff_5m and pt.get("price", 0) > 0]
            if earlier_prices and prices_5m:
                earlier_low = min(earlier_prices)
                recent_low = min(prices_5m)
                if current_price < earlier_low * 0.98 or recent_low < earlier_low * 0.98:
                    reasons.append(
                        f"Price making lower lows (${min(current_price, recent_low):.6f} < earlier low ${earlier_low:.6f}) — wait for higher low"
                    )

        return len(reasons) == 0, reasons, metrics
