"""
Market Regime Detector - Detects overall market conditions.

Regimes:
- TRENDING: Strong directional movement, elevated volume
- RANGING: Oscillating prices, normal volume
- VOLATILE: Erratic price swings, high uncertainty
- CALM: Low activity, stable prices

Each regime suggests different strategy weights for optimal performance.
"""
from enum import Enum
from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime, timedelta
from collections import defaultdict
import statistics

from app.core.database import db
from app.core.logger import get_logger
from app.services.polymarket.client import polymarket_client

logger = get_logger(__name__)


class MarketRegime(Enum):
    """Market regime classifications."""
    TRENDING = "TRENDING"     # Strong direction, follow momentum
    RANGING = "RANGING"       # Oscillating, good for mean reversion
    VOLATILE = "VOLATILE"     # High uncertainty, reduce exposure
    CALM = "CALM"            # Low activity, focus on arbitrage


# Strategy weights by regime
REGIME_STRATEGY_WEIGHTS = {
    MarketRegime.TRENDING: {
        "WHALE": 1.3,         # Follow smart money in trends
        "VOLUME_SPIKE": 1.2,  # Volume confirms trends
        "MONTE_CARLO": 1.0,
        "COMBINED": 1.0,
        "ARBITRAGE": 0.8,     # Less arb opportunities in trends
        "FADE": 0.5,          # Don't fade strong trends
    },
    MarketRegime.RANGING: {
        "FADE": 1.3,          # Mean reversion works well
        "ARBITRAGE": 1.2,     # More arb opportunities
        "MONTE_CARLO": 1.1,
        "COMBINED": 1.0,
        "WHALE": 0.8,
        "VOLUME_SPIKE": 0.7,  # Spikes less meaningful
    },
    MarketRegime.VOLATILE: {
        "MONTE_CARLO": 1.2,   # Quantitative edge helps
        "ARBITRAGE": 1.1,     # Safe plays
        "COMBINED": 0.8,
        "WHALE": 0.6,         # Even whales can be wrong
        "VOLUME_SPIKE": 0.5,  # Too noisy
        "FADE": 0.4,          # Dangerous to fade volatility
    },
    MarketRegime.CALM: {
        "ARBITRAGE": 1.5,     # Best time for arb
        "MONTE_CARLO": 1.1,
        "COMBINED": 0.9,
        "WHALE": 0.8,
        "FADE": 0.7,
        "VOLUME_SPIKE": 0.6,  # Few spikes in calm markets
    },
}

# Position size multipliers by regime
REGIME_SIZE_MULTIPLIERS = {
    MarketRegime.TRENDING: 1.1,   # Can size up in trends
    MarketRegime.RANGING: 1.0,   # Normal sizing
    MarketRegime.VOLATILE: 0.7,  # Reduce size in volatility
    MarketRegime.CALM: 1.2,      # Safe to size up
}


@dataclass
class RegimeIndicators:
    """Indicators used to determine market regime."""
    volatility: float        # Standard deviation of price changes
    volume_ratio: float      # Current volume vs average
    direction_bias: float    # % of markets moving in same direction
    price_change_avg: float  # Average absolute price change
    market_count: int        # Number of markets analyzed
    timestamp: datetime

    def to_dict(self) -> dict:
        return {
            "volatility": round(self.volatility, 2),
            "volume_ratio": round(self.volume_ratio, 2),
            "direction_bias": round(self.direction_bias, 2),
            "price_change_avg": round(self.price_change_avg, 2),
            "market_count": self.market_count,
            "timestamp": self.timestamp.isoformat()
        }


@dataclass
class RegimeState:
    """Current market regime state."""
    regime: MarketRegime
    confidence: float        # 0-100 confidence in classification
    indicators: RegimeIndicators
    strategy_weights: Dict[str, float]
    size_multiplier: float
    recommendation: str

    def to_dict(self) -> dict:
        return {
            "regime": self.regime.value,
            "confidence": round(self.confidence, 1),
            "indicators": self.indicators.to_dict(),
            "strategy_weights": {k: round(v, 2) for k, v in self.strategy_weights.items()},
            "size_multiplier": round(self.size_multiplier, 2),
            "recommendation": self.recommendation
        }


class MarketRegimeDetector:
    """
    Detects the current market regime based on market-wide indicators.

    Analyzes multiple markets to determine:
    - Overall volatility level
    - Volume patterns
    - Directional bias
    - Market activity level

    Returns regime classification with strategy recommendations.
    """

    def __init__(self):
        self._current_regime: Optional[RegimeState] = None
        self._last_update: datetime = None
        self._update_interval_minutes = 30  # Update every 30 min

        # Thresholds for regime classification
        self.volatility_high = 15.0    # High if > 15% avg price change
        self.volatility_low = 5.0      # Low if < 5%
        self.volume_high = 2.0         # High if 2x normal volume
        self.volume_low = 0.8          # Low if < 80% normal
        self.bias_threshold = 0.65     # Strong bias if > 65% same direction

    async def detect_regime(self, force_update: bool = False) -> RegimeState:
        """
        Detect current market regime.

        Args:
            force_update: Force regime recalculation

        Returns:
            RegimeState with current regime and recommendations
        """
        now = datetime.now()

        # Check if we can use cached regime
        if not force_update and self._current_regime:
            if self._last_update:
                elapsed = (now - self._last_update).total_seconds() / 60
                if elapsed < self._update_interval_minutes:
                    return self._current_regime

        try:
            # Fetch markets
            markets = await polymarket_client.get_markets(limit=100, active=True)

            if len(markets) < 10:
                logger.warning("Not enough markets for regime detection")
                return self._default_regime()

            # Calculate indicators
            indicators = self._calculate_indicators(markets)

            # Classify regime
            regime, confidence = self._classify_regime(indicators)

            # Get strategy weights
            strategy_weights = REGIME_STRATEGY_WEIGHTS[regime].copy()

            # Get size multiplier
            size_multiplier = REGIME_SIZE_MULTIPLIERS[regime]

            # Generate recommendation
            recommendation = self._generate_recommendation(regime, indicators)

            state = RegimeState(
                regime=regime,
                confidence=confidence,
                indicators=indicators,
                strategy_weights=strategy_weights,
                size_multiplier=size_multiplier,
                recommendation=recommendation
            )

            # Cache result
            self._current_regime = state
            self._last_update = now

            logger.info(
                f"Market regime: {regime.value} (confidence: {confidence:.0f}%) - "
                f"{recommendation}"
            )

            return state

        except Exception as e:
            logger.error(f"Failed to detect market regime: {e}")
            return self._default_regime()

    def _calculate_indicators(self, markets: List[Dict]) -> RegimeIndicators:
        """Calculate regime indicators from market data."""
        price_changes = []
        volume_ratios = []
        yes_biases = []

        for market in markets:
            # Skip closed markets
            if market.get("closed"):
                continue

            # Price change (absolute)
            price_change = abs(float(market.get("price_change", 0) or 0))
            price_changes.append(price_change)

            # Volume ratio (current vs average)
            current_vol = float(market.get("volume24hr", 0) or 0)
            avg_vol = float(market.get("volume_avg_7d", current_vol) or current_vol)
            if avg_vol > 0:
                volume_ratios.append(current_vol / avg_vol)

            # Direction bias (yes price > 0.55 = bullish on outcome)
            try:
                import json
                prices = json.loads(market.get("outcomePrices", "[]"))
                if len(prices) >= 2:
                    yes_price = float(prices[0])
                    yes_biases.append(1 if yes_price > 0.55 else (0 if yes_price < 0.45 else 0.5))
            except Exception:
                pass

        # Calculate aggregate metrics
        volatility = statistics.stdev(price_changes) if len(price_changes) > 1 else 0
        volume_ratio = statistics.mean(volume_ratios) if volume_ratios else 1.0
        direction_bias = statistics.mean(yes_biases) if yes_biases else 0.5
        price_change_avg = statistics.mean(price_changes) if price_changes else 0

        return RegimeIndicators(
            volatility=volatility,
            volume_ratio=volume_ratio,
            direction_bias=direction_bias,
            price_change_avg=price_change_avg,
            market_count=len(markets),
            timestamp=datetime.now()
        )

    def _classify_regime(
        self,
        indicators: RegimeIndicators
    ) -> Tuple[MarketRegime, float]:
        """
        Classify market regime based on indicators.

        Returns:
            Tuple of (regime, confidence)
        """
        volatility = indicators.volatility
        volume = indicators.volume_ratio
        bias = indicators.direction_bias

        # Calculate scores for each regime
        scores = {
            MarketRegime.TRENDING: 0,
            MarketRegime.RANGING: 0,
            MarketRegime.VOLATILE: 0,
            MarketRegime.CALM: 0,
        }

        # VOLATILE: High volatility, high volume
        if volatility > self.volatility_high:
            scores[MarketRegime.VOLATILE] += 40
        if volume > self.volume_high:
            scores[MarketRegime.VOLATILE] += 30

        # CALM: Low volatility, low volume
        if volatility < self.volatility_low:
            scores[MarketRegime.CALM] += 40
        if volume < self.volume_low:
            scores[MarketRegime.CALM] += 30

        # TRENDING: Strong directional bias
        if abs(bias - 0.5) > (self.bias_threshold - 0.5):
            scores[MarketRegime.TRENDING] += 40
            # Volume confirms trend
            if volume > 1.2:
                scores[MarketRegime.TRENDING] += 20

        # RANGING: Moderate volatility, neutral bias
        if self.volatility_low <= volatility <= self.volatility_high:
            scores[MarketRegime.RANGING] += 30
        if 0.4 <= bias <= 0.6:
            scores[MarketRegime.RANGING] += 25
        if 0.8 <= volume <= 1.5:
            scores[MarketRegime.RANGING] += 15

        # Find highest scoring regime
        best_regime = max(scores, key=scores.get)
        best_score = scores[best_regime]
        total_score = sum(scores.values()) or 1

        # Confidence based on how dominant the best score is
        confidence = (best_score / total_score) * 100

        # Minimum confidence threshold
        if confidence < 40:
            # Default to RANGING if unclear
            best_regime = MarketRegime.RANGING
            confidence = 50

        return best_regime, confidence

    def _generate_recommendation(
        self,
        regime: MarketRegime,
        indicators: RegimeIndicators
    ) -> str:
        """Generate human-readable recommendation."""
        recommendations = {
            MarketRegime.TRENDING: (
                f"Market trending (bias: {indicators.direction_bias:.0%}). "
                "Follow momentum strategies. Avoid fading."
            ),
            MarketRegime.RANGING: (
                "Market ranging. Mean reversion strategies favored. "
                "Good for arbitrage opportunities."
            ),
            MarketRegime.VOLATILE: (
                f"High volatility ({indicators.volatility:.1f}%). "
                "Reduce position sizes. Focus on quantitative edge."
            ),
            MarketRegime.CALM: (
                f"Low activity (vol ratio: {indicators.volume_ratio:.1f}x). "
                "Safe for arbitrage. Can increase position sizes."
            ),
        }
        return recommendations.get(regime, "Monitor market conditions.")

    def _default_regime(self) -> RegimeState:
        """Return default regime when detection fails."""
        return RegimeState(
            regime=MarketRegime.RANGING,
            confidence=50,
            indicators=RegimeIndicators(
                volatility=10,
                volume_ratio=1.0,
                direction_bias=0.5,
                price_change_avg=5,
                market_count=0,
                timestamp=datetime.now()
            ),
            strategy_weights=REGIME_STRATEGY_WEIGHTS[MarketRegime.RANGING],
            size_multiplier=1.0,
            recommendation="Using default regime due to detection error."
        )

    def get_strategy_weight(self, strategy: str) -> float:
        """Get weight for a specific strategy in current regime."""
        if not self._current_regime:
            return 1.0
        return self._current_regime.strategy_weights.get(strategy, 1.0)

    def get_size_multiplier(self) -> float:
        """Get position size multiplier for current regime."""
        if not self._current_regime:
            return 1.0
        return self._current_regime.size_multiplier

    def get_current_regime(self) -> Optional[MarketRegime]:
        """Get current regime without recalculating."""
        if not self._current_regime:
            return None
        return self._current_regime.regime

    def set_thresholds(
        self,
        volatility_high: float = None,
        volatility_low: float = None,
        volume_high: float = None,
        volume_low: float = None,
        bias_threshold: float = None
    ):
        """Update regime detection thresholds."""
        if volatility_high is not None:
            self.volatility_high = volatility_high
        if volatility_low is not None:
            self.volatility_low = volatility_low
        if volume_high is not None:
            self.volume_high = volume_high
        if volume_low is not None:
            self.volume_low = volume_low
        if bias_threshold is not None:
            self.bias_threshold = bias_threshold

        logger.info(
            f"Updated thresholds - Vol: [{self.volatility_low}, {self.volatility_high}], "
            f"Volume: [{self.volume_low}, {self.volume_high}], Bias: {self.bias_threshold}"
        )


# Singleton instance
regime_detector = MarketRegimeDetector()
