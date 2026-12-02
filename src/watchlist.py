import json
import os
import time
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_WATCHLIST_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "watchlist.json",
)

STAGE_DISCOVERED = "DISCOVERED"
STAGE_SCREENING = "SCREENING"
STAGE_WATCHING = "WATCHING"
STAGE_MOMENTUM_BUILDING = "MOMENTUM_BUILDING"
STAGE_ENTRY_READY = "ENTRY_READY"
STAGE_ENTERED = "ENTERED"
STAGE_REJECTED = "REJECTED"
STAGE_EXPIRED = "EXPIRED"

ACTIVE_STAGES = (
    STAGE_DISCOVERED,
    STAGE_SCREENING,
    STAGE_WATCHING,
    STAGE_MOMENTUM_BUILDING,
    STAGE_ENTRY_READY,
)

ALL_STAGES = ACTIVE_STAGES + (
    STAGE_ENTERED,
    STAGE_REJECTED,
    STAGE_EXPIRED,
)

MAX_OBSERVATIONS_PER_TOKEN = 24
DEFAULT_IDLE_EXPIRY_SECONDS = 45 * 60
DEFAULT_REJECT_COOLDOWN_SECONDS = 30 * 60
DEFAULT_EXPIRED_COOLDOWN_SECONDS = 20 * 60


class TokenWatchlist:
    """
    Persistent multi-scan watchlist bridging token discovery and entry execution.

    Tracks candidates across scan cycles through explicit lifecycle stages:
    DISCOVERED -> SCREENING -> WATCHING -> MOMENTUM_BUILDING -> ENTRY_READY -> ENTERED
    (or REJECTED / EXPIRED), while preserving all risk, position, and cooldown limits.
    """

    def __init__(self, path: str = DEFAULT_WATCHLIST_PATH):
        self.path = path
        self._tokens: Dict[str, Dict[str, Any]] = {}
        self._stats: Dict[str, int] = {
            "additions": 0,
            "promotions": 0,
            "entry_ready": 0,
            "entered": 0,
            "rejected": 0,
            "expired": 0,
            "reobservations": 0,
        }
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r") as f:
                raw = json.load(f)
            if isinstance(raw, dict) and "tokens" in raw:
                if isinstance(raw.get("tokens"), dict):
                    self._tokens = raw["tokens"]
                if isinstance(raw.get("stats"), dict):
                    for k, v in raw["stats"].items():
                        if k in self._stats and isinstance(v, (int, float)):
                            self._stats[k] = int(v)
        except Exception:
            self._tokens = {}

    def save(self) -> None:
        if not self.path:
            return
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp_path = f"{self.path}.tmp"
        payload = {
            "tokens": self._tokens,
            "stats": self._stats,
        }
        with open(tmp_path, "w") as f:
            json.dump(payload, f, indent=2)
        os.replace(tmp_path, self.path)

    def get(self, token: str) -> Optional[Dict[str, Any]]:
        return self._tokens.get(token)

    def can_observe(self, token: str, now_ts: Optional[float] = None) -> bool:
        """Return True if token can be actively observed (not ENTERED or in active cooldown)."""
        now = time.time() if now_ts is None else float(now_ts)
        rec = self._tokens.get(token)
        if not rec:
            return True
        stage = rec.get("stage")
        if stage == STAGE_ENTERED:
            return False
        if rec.get("permanent_reject"):
            return False
        if stage in (STAGE_REJECTED, STAGE_EXPIRED):
            return now >= float(rec.get("cooldown_until_ts") or 0.0)
        return True

    def upsert_discovery(
        self,
        token: str,
        symbol: str = "",
        sources: Optional[List[str]] = None,
        age_minutes: Optional[float] = None,
        now_ts: Optional[float] = None,
    ) -> Tuple[Dict[str, Any], bool]:
        """
        Add a newly discovered token or update an existing candidate's source attribution.
        Returns (record, is_new_or_reobserved).
        """
        now = time.time() if now_ts is None else float(now_ts)
        src_list = sorted({str(s) for s in (sources or []) if s})
        rec = self._tokens.get(token)

        if rec is None:
            rec = {
                "token": token,
                "symbol": symbol or token[:8],
                "stage": STAGE_DISCOVERED,
                "first_seen_ts": now,
                "last_seen_ts": now,
                "stage_updated_ts": now,
                "sources": src_list,
                "source_count": len(src_list),
                "age_minutes": age_minutes,
                "observations": [],
                "momentum_streak": 0,
                "best_score": 0.0,
                "last_score": 0.0,
                "setup_type": None,
                "rejection_reason": None,
                "permanent_reject": False,
                "cooldown_until_ts": 0.0,
            }
            self._tokens[token] = rec
            self._stats["additions"] += 1
            return rec, True

        # Existing record: merge sources, preserve ENTERED / permanent_reject
        merged_sources = sorted(set(rec.get("sources") or []) | set(src_list))
        rec["sources"] = merged_sources
        rec["source_count"] = len(merged_sources)
        if symbol and (not rec.get("symbol") or rec["symbol"] == token[:8]):
            rec["symbol"] = symbol
        if age_minutes is not None:
            rec["age_minutes"] = age_minutes

        if rec.get("stage") in (STAGE_REJECTED, STAGE_EXPIRED) and self.can_observe(token, now_ts=now):
            rec["stage"] = STAGE_SCREENING
            rec["stage_updated_ts"] = now
            rec["last_seen_ts"] = now
            rec["rejection_reason"] = None
            rec["momentum_streak"] = 0
            self._stats["reobservations"] += 1
            return rec, True

        rec["last_seen_ts"] = now
        return rec, False

    def compute_momentum_deltas(self, token: str) -> Dict[str, Any]:
        """Compute cross-scan acceleration and growth metrics from observation history."""
        rec = self._tokens.get(token)
        if not rec:
            return {
                "observation_count": 0,
                "volume_5m_growth_pct": None,
                "buyer_growth_pct": None,
                "maker_growth_pct": None,
                "price_velocity_pct": None,
                "liquidity_growth_pct": None,
                "momentum_streak": 0,
                "is_accelerating": False,
            }

        obs = rec.get("observations") or []
        n = len(obs)
        if n < 2:
            return {
                "observation_count": n,
                "volume_5m_growth_pct": None,
                "buyer_growth_pct": None,
                "maker_growth_pct": None,
                "price_velocity_pct": None,
                "liquidity_growth_pct": None,
                "momentum_streak": int(rec.get("momentum_streak") or 0),
                "is_accelerating": False,
            }

        prev = obs[-2]
        curr = obs[-1]

        def pct_delta(curr_v: Any, prev_v: Any) -> Optional[float]:
            if curr_v is None or prev_v is None:
                return None
            try:
                c = float(curr_v)
                p = float(prev_v)
            except (TypeError, ValueError):
                return None
            if p <= 0:
                return None
            return round(((c - p) / p) * 100.0, 2)

        vol_5m_g = pct_delta(curr.get("volume_5m"), prev.get("volume_5m"))
        buys_5m_g = pct_delta(curr.get("buys_5m"), prev.get("buys_5m"))
        maker_g = pct_delta(curr.get("unique_makers"), prev.get("unique_makers"))
        price_vel = pct_delta(curr.get("price"), prev.get("price"))
        liq_g = pct_delta(curr.get("liquidity"), obs[0].get("liquidity"))

        streak = int(rec.get("momentum_streak") or 0)
        is_accel = (
            streak >= 2
            or (
                (vol_5m_g is not None and vol_5m_g > 5.0)
                and ((buys_5m_g is not None and buys_5m_g > 0) or (maker_g is not None and maker_g > 0))
                and (price_vel is not None and price_vel > 0)
            )
        )

        return {
            "observation_count": n,
            "volume_5m_growth_pct": vol_5m_g,
            "buyer_growth_pct": buys_5m_g,
            "maker_growth_pct": maker_g,
            "price_velocity_pct": price_vel,
            "liquidity_growth_pct": liq_g,
            "momentum_streak": streak,
            "is_accelerating": is_accel,
        }

    def record_observation(
        self,
        token: str,
        snapshot: Dict[str, Any],
        target_stage: Optional[str] = None,
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Append a market/on-chain observation for a token, update momentum streak,
        and promote/demote its watchlist stage.
        """
        now = time.time() if now_ts is None else float(now_ts)
        rec, _ = self.upsert_discovery(
            token,
            symbol=str(snapshot.get("symbol") or ""),
            sources=snapshot.get("sources"),
            age_minutes=snapshot.get("age_minutes"),
            now_ts=now,
        )
        if rec.get("stage") == STAGE_ENTERED:
            return rec

        obs_entry = {
            "ts": now,
            "price": float(snapshot.get("price") or 0.0),
            "liquidity": float(snapshot.get("liquidity") or 0.0),
            "market_cap": float(snapshot.get("market_cap") or 0.0),
            "volume_5m": snapshot.get("volume_5m"),
            "volume_1h": snapshot.get("volume_1h"),
            "buys_5m": snapshot.get("buys_5m"),
            "sells_5m": snapshot.get("sells_5m"),
            "buys_1h": snapshot.get("buys_1h"),
            "sells_1h": snapshot.get("sells_1h"),
            "unique_makers": snapshot.get("unique_makers"),
            "top2_share_pct": snapshot.get("top2_share_pct"),
            "dev_sold": snapshot.get("dev_sold"),
            "risk_level": snapshot.get("risk_level"),
            "dump_score": snapshot.get("dump_score"),
            "opp_score": float(snapshot.get("opp_score") or 0.0),
        }

        obs = rec["observations"]
        if obs:
            prev = obs[-1]
            # Momentum improves if volume_5m or buys_5m/makers rose while score stayed healthy and price didn't dump
            vol_up = (
                obs_entry["volume_5m"] is not None
                and prev.get("volume_5m") is not None
                and float(obs_entry["volume_5m"]) >= float(prev["volume_5m"]) * 1.02
            )
            buys_up = (
                obs_entry["buys_5m"] is not None
                and prev.get("buys_5m") is not None
                and float(obs_entry["buys_5m"]) >= float(prev["buys_5m"])
                and (obs_entry["sells_5m"] is None or float(obs_entry["buys_5m"]) > float(obs_entry["sells_5m"]))
            )
            score_up = obs_entry["opp_score"] >= float(prev.get("opp_score") or 0.0)
            liq_ok = obs_entry["liquidity"] >= float(prev.get("liquidity") or 0.0) * 0.97
            if (vol_up or buys_up or score_up) and liq_ok and obs_entry["opp_score"] >= 45.0:
                rec["momentum_streak"] = int(rec.get("momentum_streak") or 0) + 1
            else:
                rec["momentum_streak"] = max(0, int(rec.get("momentum_streak") or 0) - 1)
        else:
            rec["momentum_streak"] = 1 if obs_entry["opp_score"] >= 50.0 else 0

        obs.append(obs_entry)
        if len(obs) > MAX_OBSERVATIONS_PER_TOKEN:
            rec["observations"] = obs[-MAX_OBSERVATIONS_PER_TOKEN:]

        score = obs_entry["opp_score"]
        rec["last_score"] = score
        rec["best_score"] = max(float(rec.get("best_score") or 0.0), score)
        if snapshot.get("setup_type"):
            rec["setup_type"] = snapshot["setup_type"]

        old_stage = rec["stage"]
        if target_stage in ALL_STAGES:
            new_stage = target_stage
        else:
            # Automatic stage progression based on developing opportunity
            if rec["momentum_streak"] >= 2 and score >= 60.0:
                new_stage = STAGE_MOMENTUM_BUILDING
            elif score >= 40.0:
                new_stage = STAGE_WATCHING
            else:
                new_stage = STAGE_SCREENING

        if new_stage != old_stage:
            rec["stage"] = new_stage
            rec["stage_updated_ts"] = now
            stage_rank = {s: idx for idx, s in enumerate(ACTIVE_STAGES)}
            if stage_rank.get(new_stage, -1) > stage_rank.get(old_stage, -1):
                self._stats["promotions"] += 1
            if new_stage == STAGE_ENTRY_READY:
                self._stats["entry_ready"] += 1

        return rec

    def mark_entered(self, token: str, now_ts: Optional[float] = None) -> None:
        now = time.time() if now_ts is None else float(now_ts)
        rec = self._tokens.get(token)
        if not rec:
            rec, _ = self.upsert_discovery(token, now_ts=now)
        if rec.get("stage") != STAGE_ENTERED:
            rec["stage"] = STAGE_ENTERED
            rec["stage_updated_ts"] = now
            self._stats["entered"] += 1

    def mark_rejected(
        self,
        token: str,
        reason: str,
        cooldown_seconds: float = DEFAULT_REJECT_COOLDOWN_SECONDS,
        permanent: bool = False,
        now_ts: Optional[float] = None,
    ) -> None:
        now = time.time() if now_ts is None else float(now_ts)
        rec = self._tokens.get(token)
        if not rec:
            rec, _ = self.upsert_discovery(token, now_ts=now)
        if rec.get("stage") == STAGE_ENTERED:
            return
        if rec.get("stage") != STAGE_REJECTED:
            self._stats["rejected"] += 1
        rec["stage"] = STAGE_REJECTED
        rec["stage_updated_ts"] = now
        rec["rejection_reason"] = reason
        rec["permanent_reject"] = bool(permanent)
        rec["cooldown_until_ts"] = 0.0 if permanent else (now + max(0.0, float(cooldown_seconds)))

    def expire_stale(
        self,
        now_ts: Optional[float] = None,
        max_idle_seconds: float = DEFAULT_IDLE_EXPIRY_SECONDS,
        max_age_minutes: float = 360.0,
    ) -> int:
        """Expire active watchlist candidates that have gone stale or exceeded max age."""
        now = time.time() if now_ts is None else float(now_ts)
        expired_count = 0
        for rec in self._tokens.values():
            if rec.get("stage") not in ACTIVE_STAGES:
                continue
            idle_sec = now - float(rec.get("last_seen_ts") or now)
            age_min = rec.get("age_minutes")
            too_old = age_min is not None and float(age_min) > max_age_minutes
            if idle_sec > max_idle_seconds or too_old:
                rec["stage"] = STAGE_EXPIRED
                rec["stage_updated_ts"] = now
                rec["cooldown_until_ts"] = now + DEFAULT_EXPIRED_COOLDOWN_SECONDS
                self._stats["expired"] += 1
                expired_count += 1
        return expired_count

    def get_ranked_candidates(
        self,
        stages: Optional[Tuple[str, ...]] = None,
    ) -> List[Dict[str, Any]]:
        """Return watched tokens sorted by developing opportunity score & momentum streak."""
        allowed = set(stages or (STAGE_ENTRY_READY, STAGE_MOMENTUM_BUILDING, STAGE_WATCHING))
        items = [
            rec for rec in self._tokens.values()
            if rec.get("stage") in allowed
        ]
        stage_priority = {
            STAGE_ENTRY_READY: 3,
            STAGE_MOMENTUM_BUILDING: 2,
            STAGE_WATCHING: 1,
            STAGE_SCREENING: 0,
            STAGE_DISCOVERED: 0,
        }
        items.sort(
            key=lambda r: (
                stage_priority.get(r.get("stage", ""), 0),
                float(r.get("last_score") or 0.0) + min(15.0, float(r.get("momentum_streak") or 0) * 3.0),
                int(r.get("source_count") or 1),
            ),
            reverse=True,
        )
        return items

    def get_lifecycle_stats(self) -> Dict[str, Any]:
        stage_counts = {s: 0 for s in ALL_STAGES}
        for rec in self._tokens.values():
            st = rec.get("stage")
            if st in stage_counts:
                stage_counts[st] += 1
        return {
            "total_tracked": len(self._tokens),
            "stage_counts": stage_counts,
            "lifecycle": dict(self._stats),
        }
