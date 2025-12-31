"""
Strategy Performance Tracker - Tracks and analyzes performance by strategy.

Features:
- Track win rate, PnL, and trade count by strategy
- Calculate adaptive weights based on recent performance
- Provide performance metrics for smart sizing
- Daily/weekly/monthly performance snapshots
"""
from typing import Dict, List, Any, Optional
from dataclasses import dataclass
from datetime import datetime, timedelta
from collections import defaultdict

from app.core.database import db
from app.core.logger import get_logger

logger = get_logger(__name__)


@dataclass
class StrategyStats:
    """Performance statistics for a strategy."""
    strategy_name: str
    period_days: int

    # Trade counts
    total_trades: int
    winning_trades: int
    losing_trades: int

    # Win rate
    win_rate: float  # 0-100

    # PnL metrics
    total_pnl: float
    avg_pnl: float
    max_win: float
    max_loss: float

    # Risk metrics
    profit_factor: float  # Total wins / Total losses
    avg_win: float
    avg_loss: float
    risk_reward_ratio: float

    # Time metrics
    avg_hold_time_hours: float
    last_trade_at: Optional[datetime]

    # Calculated weight
    adaptive_weight: float

    def to_dict(self) -> dict:
        return {
            "strategy_name": self.strategy_name,
            "period_days": self.period_days,
            "total_trades": self.total_trades,
            "winning_trades": self.winning_trades,
            "losing_trades": self.losing_trades,
            "win_rate": round(self.win_rate, 2),
            "total_pnl": round(self.total_pnl, 2),
            "avg_pnl": round(self.avg_pnl, 2),
            "max_win": round(self.max_win, 2),
            "max_loss": round(self.max_loss, 2),
            "profit_factor": round(self.profit_factor, 2),
            "avg_win": round(self.avg_win, 2),
            "avg_loss": round(self.avg_loss, 2),
            "risk_reward_ratio": round(self.risk_reward_ratio, 2),
            "avg_hold_time_hours": round(self.avg_hold_time_hours, 1),
            "last_trade_at": self.last_trade_at.isoformat() if self.last_trade_at else None,
            "adaptive_weight": round(self.adaptive_weight, 3)
        }


class StrategyPerformanceTracker:
    """
    Tracks and analyzes strategy performance over time.

    Uses historical trade data to:
    - Calculate win rates and PnL by strategy
    - Provide adaptive weights for position sizing
    - Identify best/worst performing strategies
    """

    def __init__(self):
        self._cache: Dict[str, StrategyStats] = {}
        self._cache_timestamp: datetime = None
        self._cache_ttl_seconds = 1800  # 30 minutes

        # Weight configuration
        self.min_trades_for_weight = 5  # Minimum trades to calculate adaptive weight
        self.base_weight = 1.0  # Default weight when not enough data

    def get_strategy_stats(
        self,
        strategy: str,
        days: int = 30
    ) -> Optional[StrategyStats]:
        """
        Get performance statistics for a strategy.

        Args:
            strategy: Strategy name
            days: Number of days to analyze

        Returns:
            StrategyStats or None if no data
        """
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()

                start_date = (datetime.now() - timedelta(days=days)).isoformat()

                # Get all closed positions for strategy
                cursor.execute("""
                    SELECT
                        realized_pnl,
                        entry_price,
                        exit_price,
                        opened_at,
                        closed_at
                    FROM positions
                    WHERE strategy_name = ?
                    AND status = 'CLOSED'
                    AND closed_at >= ?
                    ORDER BY closed_at DESC
                """, (strategy, start_date))

                rows = cursor.fetchall()

                if not rows:
                    return self._empty_stats(strategy, days)

                # Calculate metrics
                pnls = [row["realized_pnl"] or 0 for row in rows]
                wins = [p for p in pnls if p > 0]
                losses = [p for p in pnls if p < 0]

                total_trades = len(pnls)
                winning_trades = len(wins)
                losing_trades = len(losses)

                win_rate = (winning_trades / total_trades * 100) if total_trades > 0 else 0

                total_pnl = sum(pnls)
                avg_pnl = total_pnl / total_trades if total_trades > 0 else 0

                max_win = max(wins) if wins else 0
                max_loss = min(losses) if losses else 0

                total_wins = sum(wins) if wins else 0
                total_losses = abs(sum(losses)) if losses else 0
                profit_factor = total_wins / total_losses if total_losses > 0 else float('inf')

                avg_win = sum(wins) / len(wins) if wins else 0
                avg_loss = sum(losses) / len(losses) if losses else 0
                risk_reward = abs(avg_win / avg_loss) if avg_loss != 0 else float('inf')

                # Calculate average hold time
                hold_times = []
                for row in rows:
                    if row["opened_at"] and row["closed_at"]:
                        opened = datetime.fromisoformat(str(row["opened_at"]))
                        closed = datetime.fromisoformat(str(row["closed_at"]))
                        hold_times.append((closed - opened).total_seconds() / 3600)

                avg_hold_time = sum(hold_times) / len(hold_times) if hold_times else 0

                # Get last trade timestamp
                last_trade = rows[0]["closed_at"] if rows else None
                if last_trade and isinstance(last_trade, str):
                    last_trade = datetime.fromisoformat(last_trade)

                # Calculate adaptive weight
                adaptive_weight = self._calculate_adaptive_weight(
                    win_rate=win_rate,
                    profit_factor=profit_factor,
                    total_trades=total_trades,
                    avg_pnl=avg_pnl
                )

                return StrategyStats(
                    strategy_name=strategy,
                    period_days=days,
                    total_trades=total_trades,
                    winning_trades=winning_trades,
                    losing_trades=losing_trades,
                    win_rate=win_rate,
                    total_pnl=total_pnl,
                    avg_pnl=avg_pnl,
                    max_win=max_win,
                    max_loss=max_loss,
                    profit_factor=profit_factor if profit_factor != float('inf') else 999,
                    avg_win=avg_win,
                    avg_loss=avg_loss,
                    risk_reward_ratio=risk_reward if risk_reward != float('inf') else 999,
                    avg_hold_time_hours=avg_hold_time,
                    last_trade_at=last_trade,
                    adaptive_weight=adaptive_weight
                )

        except Exception as e:
            logger.error(f"Failed to get strategy stats for {strategy}: {e}")
            return self._empty_stats(strategy, days)

    def _empty_stats(self, strategy: str, days: int) -> StrategyStats:
        """Return empty stats when no data available."""
        return StrategyStats(
            strategy_name=strategy,
            period_days=days,
            total_trades=0,
            winning_trades=0,
            losing_trades=0,
            win_rate=0,
            total_pnl=0,
            avg_pnl=0,
            max_win=0,
            max_loss=0,
            profit_factor=0,
            avg_win=0,
            avg_loss=0,
            risk_reward_ratio=0,
            avg_hold_time_hours=0,
            last_trade_at=None,
            adaptive_weight=self.base_weight
        )

    def _calculate_adaptive_weight(
        self,
        win_rate: float,
        profit_factor: float,
        total_trades: int,
        avg_pnl: float
    ) -> float:
        """
        Calculate adaptive weight based on performance metrics.

        Weight formula:
        - Base: 1.0
        - Win rate contribution (40%)
        - Profit factor contribution (30%)
        - Trade volume contribution (15%)
        - Average PnL contribution (15%)
        """
        if total_trades < self.min_trades_for_weight:
            return self.base_weight

        # Win rate score (0-1)
        # 70%+ = 1.0, 60% = 0.8, 50% = 0.5, 40% = 0.3, <40% = 0.1
        if win_rate >= 70:
            wr_score = 1.0
        elif win_rate >= 60:
            wr_score = 0.8
        elif win_rate >= 50:
            wr_score = 0.5
        elif win_rate >= 40:
            wr_score = 0.3
        else:
            wr_score = 0.1

        # Profit factor score (0-1)
        # PF > 2 = 1.0, PF > 1.5 = 0.8, PF > 1 = 0.5, PF < 1 = 0.2
        if profit_factor >= 2:
            pf_score = 1.0
        elif profit_factor >= 1.5:
            pf_score = 0.8
        elif profit_factor >= 1:
            pf_score = 0.5
        else:
            pf_score = 0.2

        # Volume score (0-1)
        # More trades = more reliable data
        if total_trades >= 50:
            vol_score = 1.0
        elif total_trades >= 30:
            vol_score = 0.9
        elif total_trades >= 20:
            vol_score = 0.8
        elif total_trades >= 10:
            vol_score = 0.6
        else:
            vol_score = 0.4

        # Avg PnL score (0-1)
        if avg_pnl >= 5:
            pnl_score = 1.0
        elif avg_pnl >= 2:
            pnl_score = 0.8
        elif avg_pnl >= 0:
            pnl_score = 0.5
        elif avg_pnl >= -2:
            pnl_score = 0.3
        else:
            pnl_score = 0.1

        # Weighted combination
        combined_score = (
            wr_score * 0.40 +
            pf_score * 0.30 +
            vol_score * 0.15 +
            pnl_score * 0.15
        )

        # Map to weight (0.5 - 1.5 range)
        # combined_score 0 -> weight 0.5
        # combined_score 0.5 -> weight 1.0
        # combined_score 1 -> weight 1.5
        weight = 0.5 + combined_score

        return round(weight, 3)

    def get_adaptive_weights(
        self,
        strategies: List[str] = None,
        days: int = 30
    ) -> Dict[str, float]:
        """
        Get adaptive weights for all strategies.

        Weights are calculated based on recent performance.
        Higher performing strategies get higher weights.
        """
        if strategies is None:
            strategies = [
                "WHALE", "ARBITRAGE", "FADE",
                "MONTE_CARLO", "VOLUME_SPIKE", "COMBINED"
            ]

        weights = {}

        for strategy in strategies:
            stats = self.get_strategy_stats(strategy, days)
            weights[strategy] = stats.adaptive_weight if stats else self.base_weight

        logger.info(f"Adaptive weights (last {days}d): {weights}")
        return weights

    def get_all_strategies_summary(
        self,
        days: int = 30
    ) -> Dict[str, Any]:
        """
        Get summary of all strategy performances.
        """
        strategies = [
            "WHALE", "ARBITRAGE", "FADE",
            "MONTE_CARLO", "VOLUME_SPIKE", "COMBINED"
        ]

        all_stats = {}
        total_pnl = 0
        total_trades = 0
        total_wins = 0

        for strategy in strategies:
            stats = self.get_strategy_stats(strategy, days)
            if stats:
                all_stats[strategy] = stats.to_dict()
                total_pnl += stats.total_pnl
                total_trades += stats.total_trades
                total_wins += stats.winning_trades

        # Find best/worst
        by_win_rate = sorted(
            all_stats.items(),
            key=lambda x: x[1]["win_rate"],
            reverse=True
        )
        by_pnl = sorted(
            all_stats.items(),
            key=lambda x: x[1]["total_pnl"],
            reverse=True
        )

        return {
            "period_days": days,
            "strategies": all_stats,
            "summary": {
                "total_trades": total_trades,
                "total_wins": total_wins,
                "overall_win_rate": round(total_wins / total_trades * 100, 2) if total_trades > 0 else 0,
                "total_pnl": round(total_pnl, 2),
                "best_by_win_rate": by_win_rate[0][0] if by_win_rate else None,
                "best_by_pnl": by_pnl[0][0] if by_pnl else None,
                "worst_by_win_rate": by_win_rate[-1][0] if by_win_rate else None,
                "worst_by_pnl": by_pnl[-1][0] if by_pnl else None,
            },
            "adaptive_weights": {s: all_stats[s]["adaptive_weight"] for s in all_stats}
        }

    def record_daily_snapshot(self):
        """
        Record daily performance snapshot to database.

        Should be called once per day by scheduler.
        """
        try:
            strategies = [
                "WHALE", "ARBITRAGE", "FADE",
                "MONTE_CARLO", "VOLUME_SPIKE", "COMBINED"
            ]

            today = datetime.now().date()

            with db._get_connection() as conn:
                cursor = conn.cursor()

                for strategy in strategies:
                    stats = self.get_strategy_stats(strategy, days=1)
                    if not stats:
                        continue

                    # Check if already recorded today
                    cursor.execute("""
                        SELECT id FROM strategy_performance
                        WHERE strategy_name = ? AND date = ?
                    """, (strategy, today))

                    if cursor.fetchone():
                        # Update existing
                        cursor.execute("""
                            UPDATE strategy_performance
                            SET total_trades = ?,
                                winning_trades = ?,
                                total_pnl = ?,
                                avg_pnl = ?,
                                win_rate = ?
                            WHERE strategy_name = ? AND date = ?
                        """, (
                            stats.total_trades,
                            stats.winning_trades,
                            stats.total_pnl,
                            stats.avg_pnl,
                            stats.win_rate,
                            strategy,
                            today
                        ))
                    else:
                        # Insert new
                        cursor.execute("""
                            INSERT INTO strategy_performance
                            (strategy_name, date, total_trades, winning_trades,
                             total_pnl, avg_pnl, win_rate)
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                        """, (
                            strategy,
                            today,
                            stats.total_trades,
                            stats.winning_trades,
                            stats.total_pnl,
                            stats.avg_pnl,
                            stats.win_rate
                        ))

                conn.commit()

            logger.info(f"Recorded daily performance snapshot for {today}")

        except Exception as e:
            logger.error(f"Failed to record daily snapshot: {e}")

    def get_performance_trend(
        self,
        strategy: str,
        days: int = 30
    ) -> List[Dict]:
        """
        Get performance trend over time.

        Returns daily stats for the specified period.
        """
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()

                start_date = (datetime.now() - timedelta(days=days)).date()

                cursor.execute("""
                    SELECT date, total_trades, winning_trades, total_pnl, win_rate
                    FROM strategy_performance
                    WHERE strategy_name = ?
                    AND date >= ?
                    ORDER BY date ASC
                """, (strategy, start_date))

                rows = cursor.fetchall()

                return [
                    {
                        "date": str(row["date"]),
                        "total_trades": row["total_trades"],
                        "winning_trades": row["winning_trades"],
                        "total_pnl": row["total_pnl"],
                        "win_rate": row["win_rate"]
                    }
                    for row in rows
                ]

        except Exception as e:
            logger.error(f"Failed to get performance trend: {e}")
            return []


# Singleton instance
strategy_tracker = StrategyPerformanceTracker()
