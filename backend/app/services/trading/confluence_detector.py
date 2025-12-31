"""
Confluence Detector - Multi-strategy signal confluence detection.

Detects when multiple strategies agree on the same market direction,
boosting confidence and signal quality.

Scoring:
- 1 strategy: score x1.0 (no boost)
- 2 strategies: score x1.3 (30% boost)
- 3 strategies: score x1.6 (60% boost)
- 4+ strategies: score x2.0 (100% boost)
"""
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from collections import defaultdict

from app.core.logger import get_logger
from app.services.trading.signal_scanner import TradingSignal
from app.services.trading.strategy_performance import strategy_tracker

logger = get_logger(__name__)


# Strategy quality weights for confluence scoring
STRATEGY_WEIGHTS = {
    "ARBITRAGE": 1.5,      # Low risk, high confidence
    "MONTE_CARLO": 1.3,    # Quantitative edge
    "WHALE": 1.2,          # Smart money following
    "VOLUME_SPIKE": 1.0,   # Volume-based
    "COMBINED": 1.0,       # Multi-factor
    "FADE": 0.8,           # Contrarian (less reliable)
}

# Boost multipliers based on number of agreeing strategies
CONFLUENCE_BOOST = {
    1: 1.0,   # No boost
    2: 1.3,   # 30% boost
    3: 1.6,   # 60% boost
    4: 2.0,   # 100% boost
}


@dataclass
class ConfluenceSignal:
    """
    Enhanced trading signal with confluence data.

    Represents a signal where multiple strategies agree on
    the same market and direction.
    """
    # Base signal fields
    market_id: str
    market_question: str
    side: str  # YES or NO
    price: float

    # Confluence data
    confluence_count: int  # Number of agreeing strategies
    confluence_score: float  # Weighted confluence score
    agreeing_strategies: List[str]  # List of strategy names
    direction_agreement: float  # Percentage of signals agreeing on direction (0-100)

    # Best signal selection
    best_confidence: str  # HIGH, MEDIUM, LOW
    best_score: float  # Highest individual score
    best_strategy: str  # Strategy with best score
    best_reason: str  # Reason from best signal

    # Aggregated metadata
    weighted_score: float  # Final weighted score with boost
    original_signals: List[TradingSignal] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=datetime.utcnow)

    def to_dict(self) -> dict:
        return {
            "market_id": self.market_id,
            "market_question": self.market_question,
            "side": self.side,
            "price": self.price,
            "confluence_count": self.confluence_count,
            "confluence_score": self.confluence_score,
            "agreeing_strategies": self.agreeing_strategies,
            "direction_agreement": self.direction_agreement,
            "best_confidence": self.best_confidence,
            "best_score": self.best_score,
            "best_strategy": self.best_strategy,
            "best_reason": self.best_reason,
            "weighted_score": self.weighted_score,
            "metadata": self.metadata,
            "timestamp": self.timestamp.isoformat()
        }

    def to_trading_signal(self) -> TradingSignal:
        """Convert back to TradingSignal for compatibility."""
        return TradingSignal(
            strategy=f"CONFLUENCE_{self.confluence_count}",
            market_id=self.market_id,
            market_question=self.market_question,
            side=self.side,
            price=self.price,
            confidence=self.best_confidence,
            score=self.weighted_score,
            reason=f"Confluence {self.confluence_count}x: {', '.join(self.agreeing_strategies)}",
            metadata={
                "confluence_count": self.confluence_count,
                "confluence_score": self.confluence_score,
                "agreeing_strategies": self.agreeing_strategies,
                "direction_agreement": self.direction_agreement,
                "original_best_score": self.best_score,
                "original_best_strategy": self.best_strategy,
                **self.metadata
            },
            timestamp=self.timestamp
        )


class ConfluenceDetector:
    """
    Detects confluence when multiple strategies agree on the same market.

    Features:
    - Groups signals by market
    - Checks direction agreement (YES/NO)
    - Applies strategy quality weights
    - Boosts scores based on confluence count
    - Returns enhanced signals with confluence data
    """

    def __init__(self):
        self.strategy_weights = STRATEGY_WEIGHTS.copy()
        self.confluence_boost = CONFLUENCE_BOOST.copy()
        self.min_strategies = 2  # Minimum for confluence detection
        self.min_direction_agreement = 0.6  # 60% must agree on direction
        self._last_refresh: Optional[datetime] = None
        self._refresh_interval = timedelta(hours=1)  # Refresh weights hourly

    def load_adaptive_weights(self, days: int = 30) -> Dict[str, float]:
        """
        Load adaptive weights from strategy performance tracker.

        Falls back to static weights if no performance data available.
        """
        try:
            adaptive = strategy_tracker.get_adaptive_weights(days=days)
            merged = STRATEGY_WEIGHTS.copy()

            for strategy, weight in adaptive.items():
                if strategy in merged:
                    # Blend static and adaptive weights (70% adaptive, 30% static)
                    merged[strategy] = weight * 0.7 + STRATEGY_WEIGHTS.get(strategy, 1.0) * 0.3

            logger.info(f"Loaded adaptive weights: {merged}")
            return merged
        except Exception as e:
            logger.warning(f"Failed to load adaptive weights: {e}, using static weights")
            return STRATEGY_WEIGHTS.copy()

    def _try_refresh_weights(self):
        """Refresh strategy weights if refresh interval has passed."""
        now = datetime.utcnow()
        if self._last_refresh is None or now - self._last_refresh > self._refresh_interval:
            self.strategy_weights = self.load_adaptive_weights()
            self._last_refresh = now
            logger.debug(f"Strategy weights refreshed at {now}")

    def detect_confluence(
        self,
        signals: List[TradingSignal],
        min_strategies: int = 2
    ) -> Tuple[List[ConfluenceSignal], List[TradingSignal]]:
        """
        Detect confluence in a list of trading signals.

        Args:
            signals: List of TradingSignal from scanner
            min_strategies: Minimum strategies required for confluence

        Returns:
            Tuple of (confluence_signals, isolated_signals)
            - confluence_signals: Signals with multi-strategy agreement
            - isolated_signals: Signals that didn't achieve confluence
        """
        # Refresh strategy weights if needed (hourly)
        self._try_refresh_weights()

        if not signals:
            return [], []

        # Group signals by market_id
        market_signals: Dict[str, List[TradingSignal]] = defaultdict(list)
        for signal in signals:
            market_signals[signal.market_id].append(signal)

        confluence_signals: List[ConfluenceSignal] = []
        isolated_signals: List[TradingSignal] = []

        for market_id, market_group in market_signals.items():
            if len(market_group) >= min_strategies:
                # Check for confluence
                confluence = self._analyze_confluence(market_group)

                if confluence:
                    confluence_signals.append(confluence)
                    logger.info(
                        f"Confluence detected: {market_id} - "
                        f"{confluence.confluence_count} strategies agree "
                        f"({', '.join(confluence.agreeing_strategies)})"
                    )
                else:
                    # No agreement on direction, keep as isolated
                    isolated_signals.extend(market_group)
            else:
                # Not enough signals for confluence
                isolated_signals.extend(market_group)

        # Sort by weighted score
        confluence_signals.sort(key=lambda s: s.weighted_score, reverse=True)
        isolated_signals.sort(key=lambda s: s.score, reverse=True)

        logger.info(
            f"Confluence detection: {len(confluence_signals)} confluence, "
            f"{len(isolated_signals)} isolated from {len(signals)} total"
        )

        return confluence_signals, isolated_signals

    def _analyze_confluence(
        self,
        signals: List[TradingSignal]
    ) -> Optional[ConfluenceSignal]:
        """
        Analyze a group of signals for the same market.

        Returns:
            ConfluenceSignal if confluence found, None otherwise
        """
        if len(signals) < self.min_strategies:
            return None

        # Count votes for each direction
        yes_signals = [s for s in signals if s.side == "YES"]
        no_signals = [s for s in signals if s.side == "NO"]

        total_count = len(signals)

        # Determine dominant direction
        if len(yes_signals) >= len(no_signals):
            dominant_side = "YES"
            agreeing_signals = yes_signals
            agreement_pct = len(yes_signals) / total_count
        else:
            dominant_side = "NO"
            agreeing_signals = no_signals
            agreement_pct = len(no_signals) / total_count

        # Check minimum agreement
        if agreement_pct < self.min_direction_agreement:
            return None

        # Need at least min_strategies agreeing
        if len(agreeing_signals) < self.min_strategies:
            return None

        # Calculate confluence score
        confluence_score = self._calculate_confluence_score(agreeing_signals)

        # Get boost multiplier
        count = len(agreeing_signals)
        boost = self.confluence_boost.get(count, self.confluence_boost[4])

        # Find best signal
        best_signal = max(agreeing_signals, key=lambda s: s.score)

        # Calculate weighted final score
        weighted_score = min(confluence_score * boost, 100)

        # Upgrade confidence if confluence is strong
        best_confidence = best_signal.confidence
        if count >= 3 and best_confidence == "MEDIUM":
            best_confidence = "HIGH"
        elif count >= 2 and best_confidence == "LOW":
            best_confidence = "MEDIUM"

        # Get all strategy names
        agreeing_strategies = list(set(s.strategy for s in agreeing_signals))

        # Aggregate metadata from all signals
        aggregated_metadata = self._aggregate_metadata(agreeing_signals)

        return ConfluenceSignal(
            market_id=best_signal.market_id,
            market_question=best_signal.market_question,
            side=dominant_side,
            price=best_signal.price,
            confluence_count=count,
            confluence_score=confluence_score,
            agreeing_strategies=agreeing_strategies,
            direction_agreement=agreement_pct * 100,
            best_confidence=best_confidence,
            best_score=best_signal.score,
            best_strategy=best_signal.strategy,
            best_reason=best_signal.reason,
            weighted_score=weighted_score,
            original_signals=agreeing_signals,
            metadata=aggregated_metadata,
            timestamp=datetime.utcnow()
        )

    def _calculate_confluence_score(
        self,
        signals: List[TradingSignal]
    ) -> float:
        """
        Calculate weighted confluence score from agreeing signals.

        Weights each strategy by its quality/reliability weight.
        """
        if not signals:
            return 0.0

        total_weighted_score = 0.0
        total_weight = 0.0

        for signal in signals:
            weight = self.strategy_weights.get(signal.strategy, 1.0)
            total_weighted_score += signal.score * weight
            total_weight += weight

        if total_weight == 0:
            return 0.0

        return total_weighted_score / total_weight

    def _aggregate_metadata(
        self,
        signals: List[TradingSignal]
    ) -> Dict[str, Any]:
        """
        Aggregate metadata from all agreeing signals.
        """
        aggregated: Dict[str, Any] = {
            "strategies_detail": {},
            "avg_price": 0.0,
            "price_range": {"min": 0.0, "max": 0.0}
        }

        prices = []

        for signal in signals:
            # Store each strategy's data
            aggregated["strategies_detail"][signal.strategy] = {
                "score": signal.score,
                "confidence": signal.confidence,
                "reason": signal.reason,
                "price": signal.price,
                **signal.metadata
            }
            prices.append(signal.price)

        if prices:
            aggregated["avg_price"] = sum(prices) / len(prices)
            aggregated["price_range"] = {
                "min": min(prices),
                "max": max(prices)
            }

        return aggregated

    def merge_signals(
        self,
        confluence_signals: List[ConfluenceSignal],
        isolated_signals: List[TradingSignal],
        include_isolated: bool = True,
        min_isolated_score: float = 60.0
    ) -> List[TradingSignal]:
        """
        Merge confluence and isolated signals into unified list.

        Converts ConfluenceSignals to TradingSignals for bot compatibility.

        Args:
            confluence_signals: Signals with confluence
            isolated_signals: Single-strategy signals
            include_isolated: Whether to include isolated signals
            min_isolated_score: Minimum score for isolated signals

        Returns:
            Merged list of TradingSignal sorted by score
        """
        merged: List[TradingSignal] = []

        # Convert confluence signals
        for conf in confluence_signals:
            merged.append(conf.to_trading_signal())

        # Add isolated signals if enabled
        if include_isolated:
            for signal in isolated_signals:
                if signal.score >= min_isolated_score:
                    merged.append(signal)

        # Sort by score descending
        merged.sort(key=lambda s: s.score, reverse=True)

        return merged

    def get_confluence_summary(
        self,
        confluence_signals: List[ConfluenceSignal]
    ) -> Dict[str, Any]:
        """
        Get summary statistics for confluence detection.
        """
        if not confluence_signals:
            return {
                "total_confluence": 0,
                "by_count": {},
                "top_strategies": {},
                "avg_weighted_score": 0,
                "avg_direction_agreement": 0
            }

        by_count: Dict[int, int] = defaultdict(int)
        strategy_freq: Dict[str, int] = defaultdict(int)

        total_weighted = 0.0
        total_agreement = 0.0

        for conf in confluence_signals:
            by_count[conf.confluence_count] += 1
            for strat in conf.agreeing_strategies:
                strategy_freq[strat] += 1
            total_weighted += conf.weighted_score
            total_agreement += conf.direction_agreement

        n = len(confluence_signals)

        return {
            "total_confluence": n,
            "by_count": dict(by_count),
            "top_strategies": dict(sorted(
                strategy_freq.items(),
                key=lambda x: x[1],
                reverse=True
            )[:5]),
            "avg_weighted_score": total_weighted / n,
            "avg_direction_agreement": total_agreement / n
        }

    def update_weights(self, new_weights: Dict[str, float]):
        """Update strategy weights (e.g., from performance data)."""
        self.strategy_weights.update(new_weights)
        logger.info(f"Updated strategy weights: {self.strategy_weights}")


# Singleton instance
confluence_detector = ConfluenceDetector()
