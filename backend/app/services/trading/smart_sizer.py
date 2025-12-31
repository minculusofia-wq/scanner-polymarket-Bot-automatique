"""
Smart Position Sizer - Intelligent position sizing based on multiple factors.

Calculates optimal position size using:
- Base amount from strategy config
- Confidence multiplier (signal strength)
- Market regime multiplier (volatility adjustment)
- Win rate multiplier (historical performance)
- Liquidity multiplier (market depth)

Formula:
size = base_amount × confidence × regime × win_rate × liquidity
"""
from typing import Dict, Any, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.core.database import db
from app.core.logger import get_logger

logger = get_logger(__name__)


# Confidence multipliers based on signal confidence
CONFIDENCE_MULTIPLIERS = {
    "HIGH": 1.3,
    "MEDIUM": 1.0,
    "LOW": 0.7,
}

# Additional boost for confluence signals
CONFLUENCE_BOOST = {
    1: 1.0,   # No confluence
    2: 1.15,  # 2 strategies agree
    3: 1.25,  # 3 strategies agree
    4: 1.35,  # 4+ strategies agree
}

# Win rate multipliers
WIN_RATE_MULTIPLIERS = {
    "excellent": 1.3,   # > 70%
    "good": 1.1,        # > 60%
    "average": 1.0,     # > 50%
    "poor": 0.7,        # > 40%
    "bad": 0.5,         # < 40%
}

# Liquidity multipliers (based on USD liquidity)
LIQUIDITY_THRESHOLDS = [
    (100000, 1.0),   # >= 100k = full size
    (50000, 0.9),    # >= 50k = 90%
    (20000, 0.8),    # >= 20k = 80%
    (10000, 0.7),    # >= 10k = 70%
    (0, 0.6),        # < 10k = 60%
]


@dataclass
class SizingResult:
    """Result of position size calculation."""
    base_amount: float
    final_amount: float

    # Multipliers applied
    confidence_mult: float
    confluence_mult: float
    regime_mult: float
    win_rate_mult: float
    liquidity_mult: float

    # Metadata
    strategy: str
    market_id: str
    reason: str

    def to_dict(self) -> dict:
        return {
            "base_amount": self.base_amount,
            "final_amount": self.final_amount,
            "confidence_mult": self.confidence_mult,
            "confluence_mult": self.confluence_mult,
            "regime_mult": self.regime_mult,
            "win_rate_mult": self.win_rate_mult,
            "liquidity_mult": self.liquidity_mult,
            "strategy": self.strategy,
            "market_id": self.market_id,
            "reason": self.reason
        }


class SmartPositionSizer:
    """
    Calculates intelligent position sizes based on multiple factors.

    Adjusts position sizes dynamically based on:
    - Signal confidence and confluence
    - Market regime (volatile vs calm)
    - Historical strategy performance
    - Market liquidity
    """

    def __init__(self):
        self._strategy_stats_cache: Dict[str, Dict] = {}
        self._cache_ttl = 3600  # 1 hour cache
        self._cache_timestamp: Dict[str, datetime] = {}

        # Default limits
        self.min_position = 5.0  # Minimum $5
        self.max_position = 500.0  # Maximum $500
        self.max_portfolio_pct = 0.10  # Max 10% of portfolio per position

    def calculate_size(
        self,
        signal: Dict[str, Any],
        strategy_config: Dict[str, Any],
        market_data: Dict[str, Any],
        portfolio_value: float = 1000.0,
        regime_multiplier: float = 1.0
    ) -> SizingResult:
        """
        Calculate optimal position size for a signal.

        Args:
            signal: Trading signal dict with strategy, confidence, score, etc.
            strategy_config: Strategy configuration with position_sizing
            market_data: Market data with liquidity
            portfolio_value: Total portfolio value in USD
            regime_multiplier: Current market regime multiplier (from MarketRegimeDetector)

        Returns:
            SizingResult with calculated size and breakdown
        """
        strategy = signal.get("strategy", "UNKNOWN")
        market_id = signal.get("market_id", "")
        confidence = signal.get("confidence", "MEDIUM")

        # Get base amount from config
        position_sizing = strategy_config.get("position_sizing", {})
        if isinstance(position_sizing, str):
            import json
            position_sizing = json.loads(position_sizing)

        base_amount = float(position_sizing.get("amount", 25.0))

        # 1. Confidence multiplier
        confidence_mult = self._confidence_multiplier(
            confidence,
            signal.get("score", 50)
        )

        # 2. Confluence multiplier
        confluence_count = signal.get("metadata", {}).get("confluence_count", 1)
        confluence_mult = self._confluence_multiplier(confluence_count)

        # 3. Regime multiplier (passed from MarketRegimeDetector)
        regime_mult = max(0.5, min(1.5, regime_multiplier))

        # 4. Win rate multiplier
        win_rate_mult = self._win_rate_multiplier(strategy)

        # 5. Liquidity multiplier
        liquidity = float(market_data.get("liquidity", 0) or
                         market_data.get("liquidityNum", 0) or 0)
        liquidity_mult = self._liquidity_multiplier(liquidity)

        # Calculate final amount
        final_amount = (
            base_amount *
            confidence_mult *
            confluence_mult *
            regime_mult *
            win_rate_mult *
            liquidity_mult
        )

        # Apply limits
        max_by_portfolio = portfolio_value * self.max_portfolio_pct
        final_amount = max(self.min_position, min(final_amount, self.max_position, max_by_portfolio))

        # Round to 2 decimals
        final_amount = round(final_amount, 2)

        # Build reason string
        reason_parts = []
        if confidence_mult != 1.0:
            reason_parts.append(f"conf:{confidence_mult:.2f}")
        if confluence_mult != 1.0:
            reason_parts.append(f"confl:{confluence_mult:.2f}")
        if regime_mult != 1.0:
            reason_parts.append(f"regime:{regime_mult:.2f}")
        if win_rate_mult != 1.0:
            reason_parts.append(f"wr:{win_rate_mult:.2f}")
        if liquidity_mult != 1.0:
            reason_parts.append(f"liq:{liquidity_mult:.2f}")

        reason = f"${base_amount:.0f} → ${final_amount:.0f}"
        if reason_parts:
            reason += f" ({', '.join(reason_parts)})"

        logger.debug(f"Smart sizing for {strategy}/{market_id}: {reason}")

        return SizingResult(
            base_amount=base_amount,
            final_amount=final_amount,
            confidence_mult=confidence_mult,
            confluence_mult=confluence_mult,
            regime_mult=regime_mult,
            win_rate_mult=win_rate_mult,
            liquidity_mult=liquidity_mult,
            strategy=strategy,
            market_id=market_id,
            reason=reason
        )

    def _confidence_multiplier(
        self,
        confidence: str,
        score: float
    ) -> float:
        """
        Calculate multiplier based on confidence level and score.

        HIGH + high score = bigger boost
        LOW + low score = bigger reduction
        """
        base_mult = CONFIDENCE_MULTIPLIERS.get(confidence, 1.0)

        # Score adjustment (±10% based on score)
        if score >= 80:
            score_adj = 1.10
        elif score >= 60:
            score_adj = 1.05
        elif score >= 40:
            score_adj = 1.0
        elif score >= 20:
            score_adj = 0.95
        else:
            score_adj = 0.90

        return base_mult * score_adj

    def _confluence_multiplier(self, confluence_count: int) -> float:
        """
        Calculate multiplier based on confluence count.

        More strategies agreeing = higher confidence = bigger position.
        """
        if confluence_count >= 4:
            return CONFLUENCE_BOOST[4]
        return CONFLUENCE_BOOST.get(confluence_count, 1.0)

    def _win_rate_multiplier(self, strategy: str) -> float:
        """
        Calculate multiplier based on historical win rate.

        Uses cached stats, refreshes every hour.
        """
        stats = self._get_strategy_stats(strategy)

        if not stats or stats.get("total_trades", 0) < 5:
            # Not enough data, use default
            return 1.0

        win_rate = stats.get("win_rate", 50)

        if win_rate >= 70:
            return WIN_RATE_MULTIPLIERS["excellent"]
        elif win_rate >= 60:
            return WIN_RATE_MULTIPLIERS["good"]
        elif win_rate >= 50:
            return WIN_RATE_MULTIPLIERS["average"]
        elif win_rate >= 40:
            return WIN_RATE_MULTIPLIERS["poor"]
        else:
            return WIN_RATE_MULTIPLIERS["bad"]

    def _liquidity_multiplier(self, liquidity: float) -> float:
        """
        Calculate multiplier based on market liquidity.

        Lower liquidity = smaller position to reduce slippage.
        """
        for threshold, mult in LIQUIDITY_THRESHOLDS:
            if liquidity >= threshold:
                return mult
        return 0.6  # Minimum for very low liquidity

    def _get_strategy_stats(self, strategy: str) -> Optional[Dict]:
        """
        Get strategy statistics from database with caching.
        """
        now = datetime.now()
        cache_key = strategy

        # Check cache
        if cache_key in self._strategy_stats_cache:
            cache_time = self._cache_timestamp.get(cache_key)
            if cache_time and (now - cache_time).total_seconds() < self._cache_ttl:
                return self._strategy_stats_cache[cache_key]

        # Fetch from database
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()

                # Get stats for last 30 days
                thirty_days_ago = (now - timedelta(days=30)).isoformat()

                cursor.execute("""
                    SELECT
                        COUNT(*) as total_trades,
                        SUM(CASE WHEN realized_pnl > 0 THEN 1 ELSE 0 END) as winning_trades,
                        SUM(realized_pnl) as total_pnl,
                        AVG(realized_pnl) as avg_pnl
                    FROM positions
                    WHERE strategy_name = ?
                    AND status = 'CLOSED'
                    AND closed_at >= ?
                """, (strategy, thirty_days_ago))

                row = cursor.fetchone()

                if row and row["total_trades"] > 0:
                    total = row["total_trades"]
                    winning = row["winning_trades"] or 0
                    stats = {
                        "total_trades": total,
                        "winning_trades": winning,
                        "win_rate": (winning / total) * 100 if total > 0 else 50,
                        "total_pnl": row["total_pnl"] or 0,
                        "avg_pnl": row["avg_pnl"] or 0
                    }
                else:
                    stats = None

                # Update cache
                self._strategy_stats_cache[cache_key] = stats
                self._cache_timestamp[cache_key] = now

                return stats

        except Exception as e:
            logger.error(f"Failed to get strategy stats: {e}")
            return None

    def set_limits(
        self,
        min_position: float = None,
        max_position: float = None,
        max_portfolio_pct: float = None
    ):
        """Update position limits."""
        if min_position is not None:
            self.min_position = min_position
        if max_position is not None:
            self.max_position = max_position
        if max_portfolio_pct is not None:
            self.max_portfolio_pct = max_portfolio_pct

        logger.info(
            f"Updated limits: min=${self.min_position}, max=${self.max_position}, "
            f"portfolio={self.max_portfolio_pct*100}%"
        )

    def clear_cache(self):
        """Clear strategy stats cache."""
        self._strategy_stats_cache.clear()
        self._cache_timestamp.clear()
        logger.debug("Cleared strategy stats cache")

    def get_sizing_summary(
        self,
        signals: list,
        strategy_configs: Dict[str, Dict],
        portfolio_value: float = 1000.0
    ) -> Dict[str, Any]:
        """
        Get sizing summary for multiple signals.

        Useful for displaying in UI or logging.
        """
        total_exposure = 0.0
        by_strategy: Dict[str, float] = {}

        for signal in signals:
            strategy = signal.get("strategy", "UNKNOWN")
            config = strategy_configs.get(strategy, {})

            result = self.calculate_size(
                signal=signal,
                strategy_config=config,
                market_data=signal.get("metadata", {}),
                portfolio_value=portfolio_value
            )

            total_exposure += result.final_amount
            by_strategy[strategy] = by_strategy.get(strategy, 0) + result.final_amount

        return {
            "total_signals": len(signals),
            "total_exposure": round(total_exposure, 2),
            "exposure_pct": round((total_exposure / portfolio_value) * 100, 1) if portfolio_value > 0 else 0,
            "by_strategy": {k: round(v, 2) for k, v in by_strategy.items()},
            "avg_position": round(total_exposure / len(signals), 2) if signals else 0
        }


# Singleton instance
smart_sizer = SmartPositionSizer()
