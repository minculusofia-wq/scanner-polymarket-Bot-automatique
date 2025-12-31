"""
Feedback Loop Service - Tracks signal outcomes for continuous improvement.

Features:
- Record signal emissions and their outcomes
- Calculate signal quality metrics by strategy
- Provide score adjustments based on historical performance
- Auto-improve signal accuracy over time
"""
from typing import Dict, List, Optional, Any
from dataclasses import dataclass
from datetime import datetime, timedelta
from collections import defaultdict
import uuid

from app.core.database import db
from app.core.logger import get_logger

logger = get_logger(__name__)


@dataclass
class SignalOutcome:
    """Recorded outcome of a trading signal."""
    signal_id: str
    market_id: str
    strategy_name: str
    signal_score: float
    signal_confidence: str
    predicted_side: str
    entry_price: float
    outcome: str  # WIN, LOSS, PENDING, EXPIRED
    exit_price: Optional[float] = None
    pnl: Optional[float] = None
    pnl_pct: Optional[float] = None
    signal_timestamp: datetime = None
    outcome_timestamp: Optional[datetime] = None
    hold_duration_hours: Optional[float] = None


@dataclass
class StrategyQuality:
    """Quality metrics for a strategy's signals."""
    strategy_name: str
    period_days: int
    total_signals: int
    signals_with_outcome: int
    wins: int
    losses: int
    win_rate: float
    avg_score_winners: float
    avg_score_losers: float
    score_adjustment: float  # Multiplier for future signals


class FeedbackLoopService:
    """
    Tracks signal outcomes and provides quality-based adjustments.

    Flow:
    1. Signal emitted -> record_signal()
    2. Position closed -> record_outcome()
    3. On next scan -> adjust_signal_score() uses historical quality
    """

    def __init__(self):
        self._pending_signals: Dict[str, SignalOutcome] = {}
        self._quality_cache: Dict[str, StrategyQuality] = {}
        self._cache_timestamp: Optional[datetime] = None
        self._cache_ttl_seconds = 3600  # 1 hour

    def record_signal(
        self,
        market_id: str,
        strategy_name: str,
        score: float,
        confidence: str,
        side: str,
        price: float,
        signal_id: str = None
    ) -> str:
        """
        Record a signal that was emitted.

        Args:
            market_id: Market ID
            strategy_name: Strategy that generated the signal
            score: Signal score (0-100)
            confidence: Signal confidence (HIGH, MEDIUM, LOW)
            side: Predicted side (YES or NO)
            price: Price at signal time
            signal_id: Optional ID (generated if not provided)

        Returns:
            Signal ID for tracking
        """
        signal_id = signal_id or f"{strategy_name}_{market_id}_{datetime.utcnow().timestamp()}"

        outcome = SignalOutcome(
            signal_id=signal_id,
            market_id=market_id,
            strategy_name=strategy_name,
            signal_score=score,
            signal_confidence=confidence,
            predicted_side=side,
            entry_price=price,
            outcome="PENDING",
            signal_timestamp=datetime.utcnow()
        )

        self._pending_signals[signal_id] = outcome

        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT INTO signal_outcomes
                    (signal_id, market_id, strategy_name, signal_score, signal_confidence,
                     predicted_side, entry_price, outcome, signal_timestamp)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    signal_id, market_id, strategy_name, score, confidence,
                    side, price, "PENDING", datetime.utcnow().isoformat()
                ))
        except Exception as e:
            logger.error(f"Failed to record signal: {e}")

        return signal_id

    def record_outcome(
        self,
        signal_id: str = None,
        market_id: str = None,
        strategy_name: str = None,
        outcome: str = "WIN",
        exit_price: float = None,
        pnl: float = None,
        pnl_pct: float = None
    ) -> bool:
        """
        Record the outcome of a signal (after position closed).

        Args:
            signal_id: Signal ID (if known)
            market_id: Market ID (used if signal_id unknown)
            strategy_name: Strategy name (used if signal_id unknown)
            outcome: WIN, LOSS, or EXPIRED
            exit_price: Exit price
            pnl: Absolute PnL
            pnl_pct: Percentage PnL

        Returns:
            True if outcome was recorded
        """
        outcome_time = datetime.utcnow()

        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()

                # Find the signal
                if signal_id:
                    cursor.execute("""
                        SELECT * FROM signal_outcomes WHERE signal_id = ?
                    """, (signal_id,))
                else:
                    cursor.execute("""
                        SELECT * FROM signal_outcomes
                        WHERE market_id = ? AND strategy_name = ? AND outcome = 'PENDING'
                        ORDER BY signal_timestamp DESC LIMIT 1
                    """, (market_id, strategy_name))

                row = cursor.fetchone()
                if not row:
                    logger.warning(f"Signal not found for outcome recording")
                    return False

                signal_id = row["signal_id"]
                signal_time = datetime.fromisoformat(str(row["signal_timestamp"]))
                hold_duration = (outcome_time - signal_time).total_seconds() / 3600

                # Update the outcome
                cursor.execute("""
                    UPDATE signal_outcomes
                    SET outcome = ?, exit_price = ?, pnl = ?, pnl_pct = ?,
                        outcome_timestamp = ?, hold_duration_hours = ?
                    WHERE signal_id = ?
                """, (
                    outcome, exit_price, pnl, pnl_pct,
                    outcome_time.isoformat(), hold_duration, signal_id
                ))

                # Invalidate cache
                self._cache_timestamp = None

                logger.info(
                    f"Recorded outcome for {signal_id}: {outcome} "
                    f"(PnL: {pnl_pct:.2f}%)" if pnl_pct else f"Recorded outcome: {outcome}"
                )
                return True

        except Exception as e:
            logger.error(f"Failed to record outcome: {e}")
            return False

    def calculate_signal_quality(
        self,
        strategy_name: str,
        days: int = 30
    ) -> StrategyQuality:
        """
        Calculate quality metrics for a strategy's signals.

        Args:
            strategy_name: Strategy to analyze
            days: Number of days to analyze

        Returns:
            StrategyQuality metrics
        """
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()

                start_date = (datetime.now() - timedelta(days=days)).isoformat()

                # Get all signals with outcomes
                cursor.execute("""
                    SELECT signal_score, outcome, pnl_pct
                    FROM signal_outcomes
                    WHERE strategy_name = ?
                    AND signal_timestamp >= ?
                    AND outcome != 'PENDING'
                """, (strategy_name, start_date))

                rows = cursor.fetchall()

                if not rows:
                    return StrategyQuality(
                        strategy_name=strategy_name,
                        period_days=days,
                        total_signals=0,
                        signals_with_outcome=0,
                        wins=0,
                        losses=0,
                        win_rate=0,
                        avg_score_winners=0,
                        avg_score_losers=0,
                        score_adjustment=1.0
                    )

                # Calculate metrics
                wins = [r for r in rows if r["outcome"] == "WIN"]
                losses = [r for r in rows if r["outcome"] == "LOSS"]

                win_scores = [r["signal_score"] for r in wins if r["signal_score"]]
                loss_scores = [r["signal_score"] for r in losses if r["signal_score"]]

                total = len(rows)
                win_count = len(wins)
                loss_count = len(losses)
                win_rate = win_count / total * 100 if total > 0 else 0

                avg_win_score = sum(win_scores) / len(win_scores) if win_scores else 0
                avg_loss_score = sum(loss_scores) / len(loss_scores) if loss_scores else 0

                # Calculate score adjustment
                score_adjustment = self._calculate_adjustment(
                    win_rate=win_rate,
                    total_signals=total,
                    avg_win_score=avg_win_score,
                    avg_loss_score=avg_loss_score
                )

                return StrategyQuality(
                    strategy_name=strategy_name,
                    period_days=days,
                    total_signals=total,
                    signals_with_outcome=total,
                    wins=win_count,
                    losses=loss_count,
                    win_rate=win_rate,
                    avg_score_winners=avg_win_score,
                    avg_score_losers=avg_loss_score,
                    score_adjustment=score_adjustment
                )

        except Exception as e:
            logger.error(f"Failed to calculate signal quality: {e}")
            return StrategyQuality(
                strategy_name=strategy_name,
                period_days=days,
                total_signals=0,
                signals_with_outcome=0,
                wins=0,
                losses=0,
                win_rate=0,
                avg_score_winners=0,
                avg_score_losers=0,
                score_adjustment=1.0
            )

    def _calculate_adjustment(
        self,
        win_rate: float,
        total_signals: int,
        avg_win_score: float,
        avg_loss_score: float
    ) -> float:
        """
        Calculate score adjustment multiplier based on historical performance.

        Returns value between 0.8 and 1.2:
        - < 1.0: Strategy signals should be discounted
        - = 1.0: No adjustment
        - > 1.0: Strategy signals should be boosted
        """
        if total_signals < 5:
            return 1.0  # Not enough data

        # Base adjustment on win rate
        # 70%+ -> 1.2, 60% -> 1.1, 50% -> 1.0, 40% -> 0.9, <40% -> 0.8
        if win_rate >= 70:
            base = 1.2
        elif win_rate >= 60:
            base = 1.1
        elif win_rate >= 50:
            base = 1.0
        elif win_rate >= 40:
            base = 0.9
        else:
            base = 0.8

        # Adjust for score calibration
        # If high-score signals are losing more, reduce adjustment
        if avg_loss_score > avg_win_score and avg_loss_score > 70:
            base *= 0.95  # High score signals are failing

        return round(base, 2)

    def get_score_adjustment(self, strategy_name: str) -> float:
        """
        Get the score adjustment multiplier for a strategy.

        Uses cached values when available.
        """
        now = datetime.utcnow()

        # Check cache
        if (self._cache_timestamp and
            now - self._cache_timestamp < timedelta(seconds=self._cache_ttl_seconds) and
            strategy_name in self._quality_cache):
            return self._quality_cache[strategy_name].score_adjustment

        # Calculate and cache
        quality = self.calculate_signal_quality(strategy_name, days=30)
        self._quality_cache[strategy_name] = quality
        self._cache_timestamp = now

        return quality.score_adjustment

    def adjust_signal_score(self, signal: Any) -> float:
        """
        Adjust a signal's score based on strategy performance.

        Args:
            signal: TradingSignal or similar object with strategy and score

        Returns:
            Adjusted score
        """
        strategy = getattr(signal, 'strategy', None)
        original_score = getattr(signal, 'score', 50)

        if not strategy:
            return original_score

        adjustment = self.get_score_adjustment(strategy)
        adjusted_score = original_score * adjustment

        # Keep within bounds
        return min(max(adjusted_score, 0), 100)

    def get_all_quality_metrics(self, days: int = 30) -> Dict[str, StrategyQuality]:
        """Get quality metrics for all strategies."""
        strategies = [
            "WHALE", "ARBITRAGE", "FADE",
            "MONTE_CARLO", "VOLUME_SPIKE", "COMBINED"
        ]

        metrics = {}
        for strategy in strategies:
            metrics[strategy] = self.calculate_signal_quality(strategy, days)

        return metrics

    def get_feedback_summary(self, days: int = 30) -> Dict[str, Any]:
        """Get summary of feedback loop data."""
        metrics = self.get_all_quality_metrics(days)

        total_signals = sum(m.total_signals for m in metrics.values())
        total_wins = sum(m.wins for m in metrics.values())

        return {
            "period_days": days,
            "total_signals_tracked": total_signals,
            "total_wins": total_wins,
            "overall_win_rate": round(total_wins / total_signals * 100, 2) if total_signals > 0 else 0,
            "by_strategy": {
                name: {
                    "total_signals": q.total_signals,
                    "win_rate": round(q.win_rate, 2),
                    "score_adjustment": q.score_adjustment
                }
                for name, q in metrics.items()
            }
        }


# Singleton instance
feedback_loop = FeedbackLoopService()
