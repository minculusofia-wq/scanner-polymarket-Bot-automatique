"""
Signal Scanner - Unified scanner for all trading strategies.

Aggregates signals from:
- WHALE: Large trader detection
- ARBITRAGE: Negative risk opportunities
- FADE: Contrarian/overhyped markets
- MONTE_CARLO: Quantitative edge detection
- VOLUME_SPIKE: Unusual volume activity
- COMBINED: Multi-factor signal combination
"""
import asyncio
import json
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta
from dataclasses import dataclass, asdict
from enum import Enum

from app.core.database import db
from app.core.logger import get_logger
from app.services.polymarket.client import polymarket_client

# Strategy Services
from app.services.whale.detector import whale_detector, WhaleTrade
from app.services.strategies.negative_risk import calculate_negative_risk, ArbitrageOpportunity
from app.services.strategies.fade import analyze_fade_opportunity
from app.services.monte_carlo.calculator import mc_calculator, EdgeOpportunity
from app.services.volume.analyzer import volume_analyzer, VolumeData

# Feedback Loop
from app.services.trading.feedback_loop import feedback_loop

logger = get_logger(__name__)


class SignalType(Enum):
    """Types of trading signals."""
    WHALE = "WHALE"
    ARBITRAGE = "ARBITRAGE"
    FADE = "FADE"
    MONTE_CARLO = "MONTE_CARLO"
    VOLUME_SPIKE = "VOLUME_SPIKE"
    COMBINED = "COMBINED"


@dataclass
class TradingSignal:
    """Unified trading signal from any strategy."""
    strategy: str
    market_id: str
    market_question: str
    side: str  # YES or NO
    price: float
    confidence: str  # HIGH, MEDIUM, LOW
    score: float  # 0-100
    reason: str
    metadata: Dict[str, Any]
    timestamp: datetime

    def to_dict(self) -> dict:
        return {
            "strategy": self.strategy,
            "market_id": self.market_id,
            "market_question": self.market_question,
            "side": self.side,
            "price": self.price,
            "confidence": self.confidence,
            "score": self.score,
            "reason": self.reason,
            "metadata": self.metadata,
            "timestamp": self.timestamp.isoformat()
        }


class SignalScanner:
    """
    Unified signal scanner that aggregates all strategy signals.

    Responsibilities:
    - Scan all markets for opportunities
    - Filter signals based on strategy configs
    - Deduplicate signals across strategies
    - Rate limit API calls
    - Return prioritized signals to bot engine
    """

    def __init__(self):
        self._last_scan: Dict[str, datetime] = {}
        self._signal_cache: Dict[str, TradingSignal] = {}
        self._scan_interval_seconds = 60  # Minimum seconds between full scans

    async def scan_all_strategies(
        self,
        enabled_strategies: List[str],
        strategy_configs: Dict[str, Dict]
    ) -> List[TradingSignal]:
        """
        Scan all enabled strategies for trading signals.

        Args:
            enabled_strategies: List of enabled strategy names
            strategy_configs: Configuration for each strategy

        Returns:
            List of trading signals sorted by score
        """
        all_signals: List[TradingSignal] = []

        # Get fresh market data
        try:
            markets = await polymarket_client.get_markets(limit=200, active=True)
            logger.info(f"Scanning {len(markets)} markets for opportunities...")
        except Exception as e:
            logger.error(f"Failed to fetch markets: {e}")
            return []

        # Run enabled strategy scans in parallel
        tasks = []

        if "WHALE" in enabled_strategies:
            tasks.append(self._scan_whale(strategy_configs.get("WHALE", {})))

        if "ARBITRAGE" in enabled_strategies:
            tasks.append(self._scan_arbitrage(markets, strategy_configs.get("ARBITRAGE", {})))

        if "FADE" in enabled_strategies:
            tasks.append(self._scan_fade(markets, strategy_configs.get("FADE", {})))

        if "MONTE_CARLO" in enabled_strategies:
            tasks.append(self._scan_monte_carlo(markets, strategy_configs.get("MONTE_CARLO", {})))

        if "VOLUME_SPIKE" in enabled_strategies:
            tasks.append(self._scan_volume_spike(markets, strategy_configs.get("VOLUME_SPIKE", {})))

        if "COMBINED" in enabled_strategies:
            tasks.append(self._scan_combined(markets, strategy_configs.get("COMBINED", {})))

        # Execute all scans
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for result in results:
            if isinstance(result, Exception):
                logger.error(f"Strategy scan error: {result}")
            elif result:
                all_signals.extend(result)

        # Deduplicate by market_id (keep highest score)
        unique_signals = self._deduplicate_signals(all_signals)

        # Apply feedback loop score adjustments
        unique_signals = self._apply_feedback_adjustments(unique_signals)

        # Sort by score descending
        unique_signals.sort(key=lambda s: s.score, reverse=True)

        logger.info(f"Found {len(unique_signals)} unique signals from {len(enabled_strategies)} strategies")

        return unique_signals

    async def _scan_whale(self, config: Dict) -> List[TradingSignal]:
        """Scan for whale trading signals."""
        signals = []

        try:
            filters = config.get("filters", {})
            if isinstance(filters, str):
                filters = json.loads(filters)

            min_volume = filters.get("min_volume", 10000)
            min_score = filters.get("min_score", 50)

            # Get recent whale trades
            whale_trades = await whale_detector.scan_whale_activity()

            for trade in whale_trades:
                # Filter by minimum volume
                if trade.size_usd < min_volume:
                    continue

                # Get whale score
                whale = whale_detector.get_whale_by_address(trade.whale_address)
                whale_score = whale.whale_score if whale else 30

                if whale_score < min_score:
                    continue

                # Determine confidence based on whale score
                if whale_score >= 80:
                    confidence = "HIGH"
                elif whale_score >= 60:
                    confidence = "MEDIUM"
                else:
                    confidence = "LOW"

                signal = TradingSignal(
                    strategy="WHALE",
                    market_id=trade.market_id,
                    market_question=trade.market_question,
                    side=trade.side,
                    price=trade.price,
                    confidence=confidence,
                    score=whale_score,
                    reason=f"Whale trade ${trade.size_usd:,.0f} (score: {whale_score})",
                    metadata={
                        "whale_address": trade.whale_address,
                        "trade_size_usd": trade.size_usd,
                        "whale_score": whale_score,
                        "whale_volume": whale.total_volume_usd if whale else 0,
                        "whale_win_rate": whale.win_rate if whale else 50
                    },
                    timestamp=trade.timestamp
                )
                signals.append(signal)

        except Exception as e:
            logger.error(f"Whale scan error: {e}")

        return signals

    async def _scan_arbitrage(
        self,
        markets: List[Dict],
        config: Dict
    ) -> List[TradingSignal]:
        """Scan for arbitrage (negative risk) opportunities."""
        signals = []

        try:
            filters = config.get("filters", {})
            if isinstance(filters, str):
                filters = json.loads(filters)

            min_profit_pct = filters.get("min_profit_pct", 2.0)
            min_liquidity = filters.get("min_liquidity_per_market", 100)

            # Calculate arbitrage opportunities
            opportunities = calculate_negative_risk(markets)

            for opp in opportunities:
                if opp.profit_pct < min_profit_pct:
                    continue

                # Check liquidity
                min_liq = min([m["liquidity"] for m in opp.markets])
                if min_liq < min_liquidity:
                    continue

                # Confidence based on profit %
                if opp.profit_pct >= 5:
                    confidence = "HIGH"
                elif opp.profit_pct >= 3:
                    confidence = "MEDIUM"
                else:
                    confidence = "LOW"

                # Score: profit_pct * 10 (capped at 100)
                score = min(opp.profit_pct * 10, 100)

                # Create signal for each market in the arbitrage set
                for market in opp.markets:
                    signal = TradingSignal(
                        strategy="ARBITRAGE",
                        market_id=market["id"],
                        market_question=market["question"],
                        side="NO",  # Arbitrage buys NO on all outcomes
                        price=1 - market["yes_price"],  # NO price
                        confidence=confidence,
                        score=score,
                        reason=f"Arbitrage {opp.profit_pct:.1f}% profit ({opp.market_count} markets)",
                        metadata={
                            "event_id": opp.event_id,
                            "event_title": opp.event_title,
                            "sum_yes_price": opp.sum_yes_price,
                            "profit_pct": opp.profit_pct,
                            "market_count": opp.market_count,
                            "total_cost": opp.total_cost
                        },
                        timestamp=datetime.utcnow()
                    )
                    signals.append(signal)

        except Exception as e:
            logger.error(f"Arbitrage scan error: {e}")

        return signals

    async def _scan_fade(
        self,
        markets: List[Dict],
        config: Dict
    ) -> List[TradingSignal]:
        """Scan for fade (contrarian) opportunities."""
        signals = []

        try:
            filters = config.get("filters", {})
            if isinstance(filters, str):
                filters = json.loads(filters)

            min_price = filters.get("min_price", 0.60)
            max_price = filters.get("max_price", 0.95)
            min_liquidity = filters.get("min_liquidity", 2000)
            sentiment_threshold = filters.get("sentiment_threshold", 55)

            for market in markets:
                # Skip closed markets
                if market.get("closed"):
                    continue

                # Liquidity check
                liquidity = float(market.get("liquidityNum") or 0)
                if liquidity < min_liquidity:
                    continue

                # Analyze fade opportunity
                opportunity_side, msg, hype_score = await analyze_fade_opportunity(market)

                if not opportunity_side:
                    continue

                # Parse price
                outcome_prices = json.loads(market.get("outcomePrices", "[]"))
                if len(outcome_prices) < 2:
                    continue
                yes_price = float(outcome_prices[0])

                # Additional filters
                if not (min_price <= yes_price <= max_price):
                    continue

                # Confidence based on hype score
                if hype_score >= 80:
                    confidence = "HIGH"
                elif hype_score >= 60:
                    confidence = "MEDIUM"
                else:
                    confidence = "LOW"

                signal = TradingSignal(
                    strategy="FADE",
                    market_id=market.get("id", ""),
                    market_question=market.get("question", ""),
                    side="NO",  # Fade = bet against hype
                    price=1 - yes_price,  # NO price
                    confidence=confidence,
                    score=hype_score,
                    reason=msg,
                    metadata={
                        "yes_price": yes_price,
                        "hype_score": hype_score,
                        "liquidity": liquidity
                    },
                    timestamp=datetime.utcnow()
                )
                signals.append(signal)

        except Exception as e:
            logger.error(f"Fade scan error: {e}")

        return signals

    async def _scan_monte_carlo(
        self,
        markets: List[Dict],
        config: Dict
    ) -> List[TradingSignal]:
        """Scan for Monte Carlo edge opportunities."""
        signals = []

        try:
            filters = config.get("filters", {})
            if isinstance(filters, str):
                filters = json.loads(filters)

            min_edge_pct = filters.get("min_edge_pct", 5.0)
            min_liquidity = filters.get("min_liquidity", 5000)

            # Limit to avoid API timeouts
            scan_limit = 20
            scanned = 0

            for market in markets:
                if scanned >= scan_limit:
                    break

                # Skip closed markets
                if market.get("closed"):
                    continue

                # Liquidity check
                liquidity = float(market.get("liquidityNum") or 0)
                if liquidity < min_liquidity:
                    continue

                # Parse prices
                outcome_prices = json.loads(market.get("outcomePrices", "[]"))
                if len(outcome_prices) < 2:
                    continue

                # Prepare market dict for calculator
                market_data = {
                    "id": market.get("id"),
                    "market_id": market.get("id"),
                    "question": market.get("question"),
                    "market_question": market.get("question"),
                    "yes_price": float(outcome_prices[0]),
                    "no_price": float(outcome_prices[1]),
                    "end_date": market.get("endDateIso"),
                    "slug": market.get("slug", "")
                }

                try:
                    # Calculate edge (with timeout protection)
                    edge_opp = await asyncio.wait_for(
                        mc_calculator.calculate_edge(market_data),
                        timeout=45.0
                    )
                    scanned += 1

                    if not edge_opp:
                        continue

                    # Filter by minimum edge
                    if abs(edge_opp.edge_percent) < min_edge_pct:
                        continue

                    # Determine side and score
                    if edge_opp.recommendation == "BUY_YES":
                        side = "YES"
                        price = edge_opp.polymarket_yes_price
                    elif edge_opp.recommendation == "BUY_NO":
                        side = "NO"
                        price = edge_opp.polymarket_no_price
                    else:
                        continue  # HOLD

                    # Score based on edge magnitude
                    score = min(abs(edge_opp.edge_percent) * 5, 100)

                    signal = TradingSignal(
                        strategy="MONTE_CARLO",
                        market_id=edge_opp.market_id,
                        market_question=edge_opp.market_question,
                        side=side,
                        price=price,
                        confidence=edge_opp.confidence,
                        score=score,
                        reason=f"MC Edge {edge_opp.edge_percent:+.1f}% ({edge_opp.recommendation})",
                        metadata={
                            "mc_probability": edge_opp.mc_probability,
                            "edge": edge_opp.edge,
                            "edge_percent": edge_opp.edge_percent,
                            "asset": edge_opp.asset,
                            "target_price": edge_opp.target_price,
                            "current_price": edge_opp.current_price,
                            "sentiment_score": edge_opp.sentiment_score,
                            "sentiment_label": edge_opp.sentiment_label
                        },
                        timestamp=datetime.utcnow()
                    )
                    signals.append(signal)

                except asyncio.TimeoutError:
                    logger.warning(f"MC timeout for market {market.get('id')}")
                    scanned += 1
                except Exception as e:
                    logger.debug(f"MC calculation failed: {e}")

        except Exception as e:
            logger.error(f"Monte Carlo scan error: {e}")

        return signals

    async def _scan_volume_spike(
        self,
        markets: List[Dict],
        config: Dict
    ) -> List[TradingSignal]:
        """Scan for volume spike opportunities."""
        signals = []

        try:
            filters = config.get("filters", {})
            if isinstance(filters, str):
                filters = json.loads(filters)

            min_spike_ratio = filters.get("min_spike_ratio", 2.0)  # 2x normal volume
            min_volume = filters.get("min_volume", 10000)

            # Analyze all markets for volume
            volume_data = await volume_analyzer.analyze_all_markets()

            for vol in volume_data:
                # Filter by spike
                if not vol.is_spike:
                    continue

                if vol.volume_ratio < min_spike_ratio * 100:  # ratio is percentage
                    continue

                if vol.current_volume < min_volume:
                    continue

                # Find corresponding market for price
                market = next((m for m in markets if m.get("id") == vol.market_id), None)
                if not market:
                    continue

                outcome_prices = json.loads(market.get("outcomePrices", "[]"))
                if len(outcome_prices) < 2:
                    continue

                yes_price = float(outcome_prices[0])

                # Use direction bias from volume analyzer
                side = vol.direction_bias if vol.direction_bias != "NEUTRAL" else "YES"
                price = yes_price if side == "YES" else (1 - yes_price)

                # Score based on volume ratio
                score = volume_analyzer.get_market_volume_score(vol.market_id)

                # Confidence based on score
                if score >= 80:
                    confidence = "HIGH"
                elif score >= 50:
                    confidence = "MEDIUM"
                else:
                    confidence = "LOW"

                signal = TradingSignal(
                    strategy="VOLUME_SPIKE",
                    market_id=vol.market_id,
                    market_question=vol.market_question,
                    side=side,
                    price=price,
                    confidence=confidence,
                    score=score,
                    reason=f"Volume spike {vol.volume_ratio:.0f}% ({vol.direction_bias})",
                    metadata={
                        "current_volume": vol.current_volume,
                        "avg_volume": vol.avg_volume,
                        "volume_ratio": vol.volume_ratio,
                        "direction_bias": vol.direction_bias,
                        "direction_pct": vol.direction_pct
                    },
                    timestamp=vol.timestamp
                )
                signals.append(signal)

        except Exception as e:
            logger.error(f"Volume spike scan error: {e}")

        return signals

    async def _scan_combined(
        self,
        markets: List[Dict],
        config: Dict
    ) -> List[TradingSignal]:
        """
        Scan using combined multi-factor scoring.

        Combines:
        - Whale activity (30%)
        - Volume analysis (30%)
        - Price movement (20%)
        - Market quality (20%)
        """
        signals = []

        try:
            filters = config.get("filters", {})
            if isinstance(filters, str):
                filters = json.loads(filters)

            min_combined_score = filters.get("min_combined_score", 60)
            min_liquidity = filters.get("min_liquidity", 5000)

            # Get recent whale trades (for matching)
            recent_whale_markets = set()
            try:
                whale_trades = whale_detector.get_recent_trades(hours=24)
                recent_whale_markets = {t.market_id for t in whale_trades}
            except Exception:
                pass

            for market in markets:
                if market.get("closed"):
                    continue

                market_id = market.get("id", "")
                liquidity = float(market.get("liquidityNum") or 0)

                if liquidity < min_liquidity:
                    continue

                # Calculate combined score
                whale_score = 70 if market_id in recent_whale_markets else 0
                volume_score = volume_analyzer.get_market_volume_score(market_id)

                # Price movement score
                price_change = abs(float(market.get("price_change", 0) or 0))
                if price_change >= 20:
                    price_score = 100
                elif price_change >= 15:
                    price_score = 80
                elif price_change >= 10:
                    price_score = 60
                elif price_change >= 5:
                    price_score = 40
                else:
                    price_score = 20

                # Market quality score (based on liquidity and spread)
                if liquidity >= 100000:
                    quality_score = 100
                elif liquidity >= 50000:
                    quality_score = 80
                elif liquidity >= 20000:
                    quality_score = 60
                elif liquidity >= 10000:
                    quality_score = 40
                else:
                    quality_score = 20

                # Combined weighted score
                combined_score = (
                    whale_score * 0.30 +
                    volume_score * 0.30 +
                    price_score * 0.20 +
                    quality_score * 0.20
                )

                if combined_score < min_combined_score:
                    continue

                # Parse prices
                outcome_prices = json.loads(market.get("outcomePrices", "[]"))
                if len(outcome_prices) < 2:
                    continue

                yes_price = float(outcome_prices[0])

                # Default to YES side for combined signals
                side = "YES"
                price = yes_price

                # Confidence based on combined score
                if combined_score >= 80:
                    confidence = "HIGH"
                elif combined_score >= 60:
                    confidence = "MEDIUM"
                else:
                    confidence = "LOW"

                signal = TradingSignal(
                    strategy="COMBINED",
                    market_id=market_id,
                    market_question=market.get("question", ""),
                    side=side,
                    price=price,
                    confidence=confidence,
                    score=combined_score,
                    reason=f"Combined score {combined_score:.0f} (W:{whale_score} V:{volume_score} P:{price_score} Q:{quality_score})",
                    metadata={
                        "whale_score": whale_score,
                        "volume_score": volume_score,
                        "price_score": price_score,
                        "quality_score": quality_score,
                        "liquidity": liquidity,
                        "price_change": price_change
                    },
                    timestamp=datetime.utcnow()
                )
                signals.append(signal)

        except Exception as e:
            logger.error(f"Combined scan error: {e}")

        return signals

    def _deduplicate_signals(
        self,
        signals: List[TradingSignal]
    ) -> List[TradingSignal]:
        """
        Deduplicate signals by market_id, keeping highest score.
        """
        best_signals: Dict[str, TradingSignal] = {}

        for signal in signals:
            key = signal.market_id

            if key not in best_signals:
                best_signals[key] = signal
            elif signal.score > best_signals[key].score:
                best_signals[key] = signal

        return list(best_signals.values())

    def _apply_feedback_adjustments(
        self,
        signals: List[TradingSignal]
    ) -> List[TradingSignal]:
        """
        Apply feedback loop score adjustments based on historical performance.

        Adjusts scores based on strategy win rates and signal quality.
        """
        adjusted_signals = []

        for signal in signals:
            original_score = signal.score

            # Get adjustment from feedback loop
            adjusted_score = feedback_loop.adjust_signal_score(signal)

            if adjusted_score != original_score:
                # Create new signal with adjusted score
                signal = TradingSignal(
                    strategy=signal.strategy,
                    market_id=signal.market_id,
                    market_question=signal.market_question,
                    side=signal.side,
                    price=signal.price,
                    confidence=signal.confidence,
                    score=adjusted_score,
                    reason=signal.reason,
                    metadata={
                        **signal.metadata,
                        "original_score": original_score,
                        "feedback_adjusted": True
                    },
                    timestamp=signal.timestamp
                )
                logger.debug(
                    f"Feedback adjusted {signal.strategy} signal: "
                    f"{original_score:.1f} -> {adjusted_score:.1f}"
                )

            adjusted_signals.append(signal)

        return adjusted_signals

    def record_signal_emission(self, signal: TradingSignal) -> str:
        """
        Record a signal that was acted upon (for feedback tracking).

        Call this when the bot decides to trade on a signal.
        Returns the signal ID for later outcome recording.
        """
        return feedback_loop.record_signal(
            market_id=signal.market_id,
            strategy_name=signal.strategy,
            score=signal.score,
            confidence=signal.confidence,
            side=signal.side,
            price=signal.price
        )

    def filter_by_config(
        self,
        signal: TradingSignal,
        strategy_config: Dict
    ) -> bool:
        """
        Check if a signal passes strategy configuration filters.

        Returns:
            True if signal should be traded
        """
        # Check if strategy is enabled
        if not strategy_config.get("enabled"):
            return False

        # Check limits
        limits = strategy_config.get("limits", {})
        if isinstance(limits, str):
            limits = json.loads(limits)

        # Check max trades per day
        max_trades = limits.get("max_trades_per_day", 0)
        if max_trades > 0:
            today_trades = self._get_today_trade_count(signal.strategy)
            if today_trades >= max_trades:
                logger.debug(f"Max trades reached for {signal.strategy}")
                return False

        return True

    def _get_today_trade_count(self, strategy: str) -> int:
        """Get number of trades today for a strategy."""
        try:
            today = datetime.now().date()
            with db._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT COUNT(*) as count
                    FROM trades
                    WHERE strategy_name = ?
                    AND DATE(timestamp) = ?
                """, (strategy, today))
                result = cursor.fetchone()
                return result["count"] if result else 0
        except Exception as e:
            logger.error(f"Failed to get trade count: {e}")
            return 0


# Singleton instance
signal_scanner = SignalScanner()
