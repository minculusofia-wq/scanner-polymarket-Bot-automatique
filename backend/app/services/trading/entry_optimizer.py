"""
Entry Optimizer - Optimizes trade entry timing for better prices.

Validates entry conditions:
- Spread check (bid-ask spread < threshold)
- Liquidity check (sufficient depth)
- Momentum check (price stability)
- Cooldown check (no recent trades on same market)
- Time-of-day check (avoid low-activity periods)

Helps avoid bad entries due to poor market conditions.
"""
from typing import Dict, Any, Optional, Tuple, List
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum

from app.core.database import db
from app.core.logger import get_logger

logger = get_logger(__name__)


class EntryCheckStatus(Enum):
    """Status of entry check."""
    PASS = "PASS"
    FAIL = "FAIL"
    WARN = "WARN"


@dataclass
class EntryCheck:
    """Result of a single entry check."""
    name: str
    status: EntryCheckStatus
    message: str
    value: Optional[float] = None
    threshold: Optional[float] = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status.value,
            "message": self.message,
            "value": self.value,
            "threshold": self.threshold
        }


@dataclass
class EntryOptimizationResult:
    """Complete entry optimization result."""
    can_enter: bool
    overall_score: float  # 0-100 score for entry quality
    checks: List[EntryCheck]
    recommendation: str
    suggested_delay_minutes: int  # 0 if can enter now

    def to_dict(self) -> dict:
        return {
            "can_enter": self.can_enter,
            "overall_score": round(self.overall_score, 1),
            "checks": [c.to_dict() for c in self.checks],
            "recommendation": self.recommendation,
            "suggested_delay_minutes": self.suggested_delay_minutes
        }


class EntryOptimizer:
    """
    Optimizes trade entry timing by validating market conditions.

    Checks multiple factors before allowing entry:
    - Market spread and liquidity
    - Recent price momentum
    - Trade cooldown periods
    - Time-of-day activity patterns
    """

    def __init__(self):
        # Default thresholds
        self.max_spread_pct = 2.0      # Max 2% spread
        self.min_liquidity = 5000      # Min $5k liquidity
        self.max_momentum_pct = 10.0   # Max 10% recent price change
        self.cooldown_hours = 1.0      # 1 hour between trades on same market
        self.min_score_to_enter = 60   # Minimum score to proceed

        # Time-of-day weights (UTC hours)
        # Higher = better trading hours
        self.hour_weights = {
            0: 0.6, 1: 0.5, 2: 0.5, 3: 0.5, 4: 0.6, 5: 0.7,
            6: 0.8, 7: 0.9, 8: 1.0, 9: 1.0, 10: 1.0, 11: 1.0,
            12: 1.0, 13: 1.0, 14: 1.0, 15: 1.0, 16: 1.0, 17: 0.9,
            18: 0.8, 19: 0.7, 20: 0.7, 21: 0.7, 22: 0.6, 23: 0.6
        }

    def should_enter(
        self,
        signal: Dict[str, Any],
        market_data: Dict[str, Any]
    ) -> EntryOptimizationResult:
        """
        Check if conditions are favorable for entry.

        Args:
            signal: Trading signal with market_id, side, price, etc.
            market_data: Market data with liquidity, spread, prices, etc.

        Returns:
            EntryOptimizationResult with can_enter flag and details
        """
        checks: List[EntryCheck] = []
        market_id = signal.get("market_id", "")

        # 1. Spread check
        spread_check = self._check_spread(market_data)
        checks.append(spread_check)

        # 2. Liquidity check
        liquidity_check = self._check_liquidity(market_data)
        checks.append(liquidity_check)

        # 3. Momentum check
        momentum_check = self._check_momentum(market_data, signal.get("side", "YES"))
        checks.append(momentum_check)

        # 4. Cooldown check
        cooldown_check = self._check_cooldown(market_id)
        checks.append(cooldown_check)

        # 5. Time-of-day check
        time_check = self._check_time_of_day()
        checks.append(time_check)

        # Calculate overall score
        overall_score = self._calculate_score(checks)

        # Determine if can enter
        failed_checks = [c for c in checks if c.status == EntryCheckStatus.FAIL]
        warnings = [c for c in checks if c.status == EntryCheckStatus.WARN]

        can_enter = len(failed_checks) == 0 and overall_score >= self.min_score_to_enter

        # Generate recommendation
        if can_enter:
            if warnings:
                recommendation = f"Entry OK with cautions: {', '.join(w.name for w in warnings)}"
            else:
                recommendation = "All checks passed. Good entry conditions."
        else:
            failed_names = [c.name for c in failed_checks]
            recommendation = f"Entry blocked: {', '.join(failed_names)}"

        # Calculate suggested delay
        suggested_delay = 0
        if not can_enter:
            # If cooldown failed, suggest waiting for cooldown
            if "Cooldown" in [c.name for c in failed_checks]:
                suggested_delay = int(self.cooldown_hours * 60)
            # If momentum is bad, suggest short wait
            elif "Momentum" in [c.name for c in failed_checks]:
                suggested_delay = 15
            # If liquidity is bad, suggest longer wait
            elif "Liquidity" in [c.name for c in failed_checks]:
                suggested_delay = 30
            else:
                suggested_delay = 10

        logger.debug(
            f"Entry optimization for {market_id}: score={overall_score:.0f}, "
            f"can_enter={can_enter}, checks={len(checks)-len(failed_checks)}/{len(checks)} passed"
        )

        return EntryOptimizationResult(
            can_enter=can_enter,
            overall_score=overall_score,
            checks=checks,
            recommendation=recommendation,
            suggested_delay_minutes=suggested_delay
        )

    def _check_spread(self, market_data: Dict) -> EntryCheck:
        """Check if bid-ask spread is acceptable."""
        import json

        try:
            # Get prices
            prices = market_data.get("outcomePrices", "[]")
            if isinstance(prices, str):
                prices = json.loads(prices)

            if len(prices) >= 2:
                yes_price = float(prices[0])
                no_price = float(prices[1])
                # Spread = how much YES + NO exceeds 1.0
                spread = (yes_price + no_price - 1) * 100
            else:
                spread = 0

            if spread <= self.max_spread_pct:
                return EntryCheck(
                    name="Spread",
                    status=EntryCheckStatus.PASS,
                    message=f"Spread {spread:.1f}% is acceptable",
                    value=spread,
                    threshold=self.max_spread_pct
                )
            elif spread <= self.max_spread_pct * 1.5:
                return EntryCheck(
                    name="Spread",
                    status=EntryCheckStatus.WARN,
                    message=f"Spread {spread:.1f}% is elevated",
                    value=spread,
                    threshold=self.max_spread_pct
                )
            else:
                return EntryCheck(
                    name="Spread",
                    status=EntryCheckStatus.FAIL,
                    message=f"Spread {spread:.1f}% exceeds {self.max_spread_pct}%",
                    value=spread,
                    threshold=self.max_spread_pct
                )

        except Exception as e:
            logger.debug(f"Spread check error: {e}")
            return EntryCheck(
                name="Spread",
                status=EntryCheckStatus.WARN,
                message="Could not calculate spread",
                value=None,
                threshold=self.max_spread_pct
            )

    def _check_liquidity(self, market_data: Dict) -> EntryCheck:
        """Check if market has sufficient liquidity."""
        liquidity = float(
            market_data.get("liquidityNum", 0) or
            market_data.get("liquidity", 0) or 0
        )

        if liquidity >= self.min_liquidity:
            return EntryCheck(
                name="Liquidity",
                status=EntryCheckStatus.PASS,
                message=f"Liquidity ${liquidity:,.0f} is sufficient",
                value=liquidity,
                threshold=self.min_liquidity
            )
        elif liquidity >= self.min_liquidity * 0.5:
            return EntryCheck(
                name="Liquidity",
                status=EntryCheckStatus.WARN,
                message=f"Liquidity ${liquidity:,.0f} is low",
                value=liquidity,
                threshold=self.min_liquidity
            )
        else:
            return EntryCheck(
                name="Liquidity",
                status=EntryCheckStatus.FAIL,
                message=f"Liquidity ${liquidity:,.0f} below ${self.min_liquidity:,.0f}",
                value=liquidity,
                threshold=self.min_liquidity
            )

    def _check_momentum(self, market_data: Dict, side: str) -> EntryCheck:
        """
        Check recent price momentum.

        Avoid entering when price is moving strongly against our direction.
        """
        price_change = float(market_data.get("price_change", 0) or 0)

        # For YES side, negative price change is bad (price dropping)
        # For NO side, positive price change is bad (YES price rising)
        if side == "YES":
            adverse_change = -price_change  # Negative change is adverse for YES
        else:
            adverse_change = price_change   # Positive change is adverse for NO

        # Check absolute momentum
        abs_change = abs(price_change)

        if abs_change <= self.max_momentum_pct * 0.5:
            return EntryCheck(
                name="Momentum",
                status=EntryCheckStatus.PASS,
                message=f"Price stable ({price_change:+.1f}%)",
                value=price_change,
                threshold=self.max_momentum_pct
            )
        elif abs_change <= self.max_momentum_pct:
            # Warn if moving against us
            if adverse_change > 0:
                return EntryCheck(
                    name="Momentum",
                    status=EntryCheckStatus.WARN,
                    message=f"Price moving against entry ({price_change:+.1f}%)",
                    value=price_change,
                    threshold=self.max_momentum_pct
                )
            else:
                return EntryCheck(
                    name="Momentum",
                    status=EntryCheckStatus.PASS,
                    message=f"Price moving in our favor ({price_change:+.1f}%)",
                    value=price_change,
                    threshold=self.max_momentum_pct
                )
        else:
            return EntryCheck(
                name="Momentum",
                status=EntryCheckStatus.FAIL,
                message=f"High volatility ({price_change:+.1f}%), wait for stability",
                value=price_change,
                threshold=self.max_momentum_pct
            )

    def _check_cooldown(self, market_id: str) -> EntryCheck:
        """Check if cooldown has passed since last trade on this market."""
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()

                # Get last trade on this market
                cursor.execute("""
                    SELECT opened_at FROM positions
                    WHERE market_id = ?
                    ORDER BY opened_at DESC
                    LIMIT 1
                """, (market_id,))

                row = cursor.fetchone()

                if not row:
                    return EntryCheck(
                        name="Cooldown",
                        status=EntryCheckStatus.PASS,
                        message="No previous trades on this market",
                        value=None,
                        threshold=self.cooldown_hours
                    )

                last_trade = datetime.fromisoformat(str(row["opened_at"]))
                hours_since = (datetime.now() - last_trade).total_seconds() / 3600

                if hours_since >= self.cooldown_hours:
                    return EntryCheck(
                        name="Cooldown",
                        status=EntryCheckStatus.PASS,
                        message=f"Last trade {hours_since:.1f}h ago",
                        value=hours_since,
                        threshold=self.cooldown_hours
                    )
                else:
                    remaining = self.cooldown_hours - hours_since
                    return EntryCheck(
                        name="Cooldown",
                        status=EntryCheckStatus.FAIL,
                        message=f"Cooldown active, {remaining*60:.0f} min remaining",
                        value=hours_since,
                        threshold=self.cooldown_hours
                    )

        except Exception as e:
            logger.debug(f"Cooldown check error: {e}")
            return EntryCheck(
                name="Cooldown",
                status=EntryCheckStatus.PASS,
                message="Could not check cooldown",
                value=None,
                threshold=self.cooldown_hours
            )

    def _check_time_of_day(self) -> EntryCheck:
        """Check if current time is good for trading."""
        current_hour = datetime.utcnow().hour
        weight = self.hour_weights.get(current_hour, 0.7)

        if weight >= 0.9:
            return EntryCheck(
                name="TimeOfDay",
                status=EntryCheckStatus.PASS,
                message=f"Good trading hour (UTC {current_hour}:00)",
                value=weight * 100,
                threshold=90
            )
        elif weight >= 0.7:
            return EntryCheck(
                name="TimeOfDay",
                status=EntryCheckStatus.WARN,
                message=f"Moderate activity hour (UTC {current_hour}:00)",
                value=weight * 100,
                threshold=90
            )
        else:
            return EntryCheck(
                name="TimeOfDay",
                status=EntryCheckStatus.WARN,
                message=f"Low activity hour (UTC {current_hour}:00)",
                value=weight * 100,
                threshold=90
            )

    def _calculate_score(self, checks: List[EntryCheck]) -> float:
        """Calculate overall entry score from checks."""
        if not checks:
            return 50.0

        score = 100.0

        for check in checks:
            if check.status == EntryCheckStatus.FAIL:
                score -= 30  # Major penalty
            elif check.status == EntryCheckStatus.WARN:
                score -= 10  # Minor penalty

        return max(0, min(100, score))

    def set_thresholds(
        self,
        max_spread_pct: float = None,
        min_liquidity: float = None,
        max_momentum_pct: float = None,
        cooldown_hours: float = None,
        min_score: float = None
    ):
        """Update entry optimization thresholds."""
        if max_spread_pct is not None:
            self.max_spread_pct = max_spread_pct
        if min_liquidity is not None:
            self.min_liquidity = min_liquidity
        if max_momentum_pct is not None:
            self.max_momentum_pct = max_momentum_pct
        if cooldown_hours is not None:
            self.cooldown_hours = cooldown_hours
        if min_score is not None:
            self.min_score_to_enter = min_score

        logger.info(
            f"Updated entry thresholds - Spread: {self.max_spread_pct}%, "
            f"Liquidity: ${self.min_liquidity}, Cooldown: {self.cooldown_hours}h"
        )

    def quick_check(self, market_data: Dict) -> Tuple[bool, str]:
        """
        Quick pass/fail check without full optimization.

        Returns:
            (can_enter, reason)
        """
        import json

        # Quick liquidity check
        liquidity = float(
            market_data.get("liquidityNum", 0) or
            market_data.get("liquidity", 0) or 0
        )
        if liquidity < self.min_liquidity * 0.5:
            return False, f"Liquidity too low: ${liquidity:,.0f}"

        # Quick spread check
        try:
            prices = market_data.get("outcomePrices", "[]")
            if isinstance(prices, str):
                prices = json.loads(prices)

            if len(prices) >= 2:
                spread = (float(prices[0]) + float(prices[1]) - 1) * 100
                if spread > self.max_spread_pct * 2:
                    return False, f"Spread too wide: {spread:.1f}%"
        except Exception:
            pass

        return True, "Quick checks passed"


# Singleton instance
entry_optimizer = EntryOptimizer()
