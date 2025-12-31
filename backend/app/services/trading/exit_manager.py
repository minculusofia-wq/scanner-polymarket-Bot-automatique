"""
Exit Manager - Handles automatic position exits based on strategy rules

Supported Exit Conditions:
- Common: Take Profit, Stop Loss, Trailing Stop
- Dynamic: Partial TP, Breakeven Stop, Signal Reversal
- WHALE: Time-based exits (max_hold_hours)
- ARBITRAGE: Auto-close on resolve, early exit profit
- FADE: Mean reversion target, sentiment reversal
- MONTE_CARLO: Edge disappearance, time decay
- VOLUME_SPIKE: Volume normalization exit
- COMBINED: Multi-factor re-evaluation
"""
import asyncio
import json
from typing import Dict, Optional, Tuple, List
from datetime import datetime, timedelta
from dataclasses import dataclass
from app.core.database import db
from app.core.logger import get_logger
from app.services.trading.executor import executor
from app.services.trading.position_manager import position_manager

logger = get_logger(__name__)


@dataclass
class ExitDecision:
    """Result of exit check with details."""
    should_exit: bool
    reason: Optional[str]
    exit_quantity_pct: float = 1.0  # 1.0 = full exit, 0.5 = partial
    update_stop: Optional[float] = None  # New stop level if any


class ExitManager:
    """
    Manages automatic exits for positions:
    - Take Profit / Stop Loss
    - Trailing Stop
    - Dynamic exits (partial TP, breakeven stop, signal reversal)
    - Time-based exits
    - Strategy-specific exits (mean reversion, edge disappearance, etc.)
    """

    def __init__(self):
        # Dynamic exit settings
        self.partial_tp_enabled = True
        self.partial_tp_threshold = 15.0  # Take partial at +15%
        self.partial_tp_pct = 0.5  # Take 50% of position

        self.breakeven_stop_enabled = True
        self.breakeven_threshold = 10.0  # Move to breakeven at +10%

        self.signal_reversal_enabled = True
        self.min_reversal_signals = 2  # Need 2+ opposite signals
    
    def check_exit_conditions(self, position: Dict) -> Tuple[bool, Optional[str]]:
        """
        Check if a position should be exited
        
        Returns:
            (should_exit, exit_reason)
        """
        strategy_name = position["strategy_name"]
        
        # Get strategy config
        strategy_config = self._get_strategy_config(strategy_name)
        if not strategy_config:
            return False, None
        
        # Parse exit rules
        exit_rules = strategy_config.get("exit_rules", {})
        if isinstance(exit_rules, str):
            exit_rules = json.loads(exit_rules)
        
        # Check common exits first
        should_exit, reason = self._check_common_exits(position, exit_rules)
        if should_exit:
            return True, reason
        
        # Check strategy-specific exits
        if strategy_name == "WHALE":
            return self._check_whale_exits(position, exit_rules)
        elif strategy_name == "ARBITRAGE":
            return self._check_arbitrage_exits(position, exit_rules)
        elif strategy_name == "FADE":
            return self._check_fade_exits(position, exit_rules)
        elif strategy_name == "MONTE_CARLO":
            return self._check_monte_carlo_exits(position, exit_rules)
        elif strategy_name == "VOLUME_SPIKE":
            return self._check_volume_spike_exits(position, exit_rules)
        elif strategy_name == "COMBINED":
            return self._check_combined_exits(position, exit_rules)

        return False, None
    
    def _check_common_exits(
        self,
        position: Dict,
        exit_rules: Dict
    ) -> Tuple[bool, Optional[str]]:
        """
        Check common exit conditions (TP, SL, Trailing Stop)
        """
        current_price = position.get("current_price")
        entry_price = position["entry_price"]
        side = position["side"]
        
        if not current_price:
            return False, None
        
        # Calculate current P&L %
        if side == "YES":
            pnl_pct = ((current_price - entry_price) / entry_price) * 100
        else:  # NO
            pnl_pct = ((entry_price - current_price) / entry_price) * 100
        
        # Check Take Profit
        take_profit_pct = exit_rules.get("take_profit_pct", 0)
        if take_profit_pct > 0 and pnl_pct >= take_profit_pct:
            return True, "TAKE_PROFIT"
        
        # Check Stop Loss
        stop_loss_pct = exit_rules.get("stop_loss_pct", 0)
        if stop_loss_pct > 0 and pnl_pct <= -stop_loss_pct:
            return True, "STOP_LOSS"
        
        # Check Trailing Stop
        trailing_stop_enabled = exit_rules.get("trailing_stop_enabled", False)
        trailing_stop_pct = exit_rules.get("trailing_stop_pct", 0)
        
        if trailing_stop_enabled and trailing_stop_pct > 0:
            highest_price = position.get("highest_price", entry_price)
            
            if side == "YES":
                # For YES, check if price dropped from highest
                drop_pct = ((highest_price - current_price) / highest_price) * 100
                if drop_pct >= trailing_stop_pct:
                    return True, "TRAILING_STOP"
            else:  # NO
                # For NO, check if price rose from lowest
                rise_pct = ((current_price - highest_price) / highest_price) * 100
                if rise_pct >= trailing_stop_pct:
                    return True, "TRAILING_STOP"
        
        return False, None

    def check_dynamic_exits(self, position: Dict) -> ExitDecision:
        """
        Check dynamic exit conditions.

        Returns ExitDecision with partial exit or stop update info.
        """
        current_price = position.get("current_price")
        entry_price = position["entry_price"]
        side = position["side"]

        if not current_price:
            return ExitDecision(should_exit=False, reason=None)

        # Calculate current P&L %
        if side == "YES":
            pnl_pct = ((current_price - entry_price) / entry_price) * 100
        else:
            pnl_pct = ((entry_price - current_price) / entry_price) * 100

        # 1. Check partial take profit
        if self.partial_tp_enabled:
            partial_taken = position.get("partial_taken", False)
            if not partial_taken and pnl_pct >= self.partial_tp_threshold:
                logger.info(
                    f"Partial TP triggered for position {position['id']}: "
                    f"+{pnl_pct:.1f}% >= {self.partial_tp_threshold}%"
                )
                return ExitDecision(
                    should_exit=True,
                    reason="PARTIAL_TAKE_PROFIT",
                    exit_quantity_pct=self.partial_tp_pct
                )

        # 2. Check breakeven stop
        if self.breakeven_stop_enabled:
            if pnl_pct >= self.breakeven_threshold:
                current_stop = position.get("stop_loss_price")
                # Only update if not already at breakeven
                if not current_stop or current_stop != entry_price:
                    logger.info(
                        f"Moving stop to breakeven for position {position['id']}: "
                        f"+{pnl_pct:.1f}% >= {self.breakeven_threshold}%"
                    )
                    return ExitDecision(
                        should_exit=False,
                        reason=None,
                        update_stop=entry_price
                    )

        # 3. Check signal reversal
        if self.signal_reversal_enabled:
            reversal = self._check_signal_reversal(position)
            if reversal:
                return ExitDecision(
                    should_exit=True,
                    reason="SIGNAL_REVERSAL"
                )

        return ExitDecision(should_exit=False, reason=None)

    def _check_signal_reversal(self, position: Dict) -> bool:
        """
        Check if new signals suggest opposite direction.

        Exit if multiple strategies now recommend opposite side.
        """
        try:
            from app.services.trading.signal_scanner import signal_scanner

            market_id = position.get("market_id")
            current_side = position.get("side")

            if not market_id or not current_side:
                return False

            # Get current signals for this market (from cache if available)
            # This would require the scanner to have recent data
            # For now, we'll check the database for recent signals
            with db._get_connection() as conn:
                cursor = conn.cursor()

                # Look for recent signals on this market
                one_hour_ago = (datetime.now() - timedelta(hours=1)).isoformat()

                cursor.execute("""
                    SELECT strategy_name, side, score
                    FROM signals
                    WHERE market_id = ?
                    AND timestamp >= ?
                """, (market_id, one_hour_ago))

                recent_signals = cursor.fetchall()

                if not recent_signals:
                    return False

                # Count opposite signals
                opposite_count = 0
                for signal in recent_signals:
                    if signal["side"] != current_side and signal["score"] >= 60:
                        opposite_count += 1

                if opposite_count >= self.min_reversal_signals:
                    logger.info(
                        f"Signal reversal detected for {market_id}: "
                        f"{opposite_count} opposite signals"
                    )
                    return True

        except Exception as e:
            logger.debug(f"Could not check signal reversal: {e}")

        return False

    def execute_partial_exit(
        self,
        position_id: int,
        exit_pct: float,
        exit_reason: str
    ) -> bool:
        """
        Execute partial exit for a position.

        Args:
            position_id: Position ID
            exit_pct: Percentage of position to exit (0.0-1.0)
            exit_reason: Reason for exit

        Returns:
            True if successful
        """
        try:
            position = position_manager.get_position(position_id)
            if not position:
                logger.error(f"Position {position_id} not found")
                return False

            # Calculate partial quantity
            total_quantity = position["quantity"]
            exit_quantity = total_quantity * exit_pct

            # Execute partial exit
            entry_side = position["side"]
            exit_side = "SELL" if entry_side == "YES" else "BUY"
            market_id = position["market_id"]

            current_price = position.get("current_price")
            if not current_price:
                current_price = executor.get_market_price(market_id)

            if not current_price:
                logger.error(f"Cannot get price for {market_id}")
                return False

            result = executor.create_limit_order(
                token_id=market_id,
                side=exit_side,
                amount=exit_quantity,
                price=current_price
            )

            if result.get("status") in ["FILLED", "PENDING"]:
                # Update position quantity and mark partial taken
                remaining_quantity = total_quantity - exit_quantity
                position_manager.update_position(
                    position_id=position_id,
                    quantity=remaining_quantity,
                    partial_taken=True
                )

                logger.info(
                    f"Partial exit {position_id}: {exit_pct*100:.0f}% "
                    f"({exit_quantity} units) - {exit_reason}"
                )
                return True
            else:
                logger.error(f"Partial exit failed: {result.get('error')}")
                return False

        except Exception as e:
            logger.error(f"Failed partial exit for {position_id}: {e}")
            return False

    def update_position_stop(
        self,
        position_id: int,
        new_stop: float
    ) -> bool:
        """
        Update stop loss level for a position.
        """
        try:
            position_manager.update_position(
                position_id=position_id,
                stop_loss_price=new_stop
            )
            logger.info(f"Updated stop for position {position_id} to {new_stop}")
            return True
        except Exception as e:
            logger.error(f"Failed to update stop: {e}")
            return False

    def _check_whale_exits(
        self,
        position: Dict,
        exit_rules: Dict
    ) -> Tuple[bool, Optional[str]]:
        """
        Check Whale strategy specific exits
        """
        # Time-based exit
        max_hold_hours = exit_rules.get("max_hold_hours", 0)
        if max_hold_hours > 0:
            opened_at = position.get("opened_at")
            if opened_at:
                if isinstance(opened_at, str):
                    opened_at = datetime.fromisoformat(opened_at)
                
                hours_held = (datetime.now() - opened_at).total_seconds() / 3600
                if hours_held >= max_hold_hours:
                    return True, "TIME_EXIT"
        
        return False, None
    
    def _check_arbitrage_exits(
        self,
        position: Dict,
        exit_rules: Dict
    ) -> Tuple[bool, Optional[str]]:
        """
        Check Arbitrage strategy specific exits
        """
        # Auto close on resolve
        auto_close = exit_rules.get("auto_close_on_resolve", True)
        if auto_close:
            # TODO: Check if market is resolved
            # This would require querying Polymarket API
            pass
        
        # Early exit if profit target reached
        early_exit_profit = exit_rules.get("early_exit_profit_pct", 0)
        if early_exit_profit > 0:
            pnl_pct = position.get("unrealized_pnl_pct", 0)
            if pnl_pct >= early_exit_profit:
                return True, "EARLY_EXIT_PROFIT"
        
        return False, None
    
    def _check_fade_exits(
        self,
        position: Dict,
        exit_rules: Dict
    ) -> Tuple[bool, Optional[str]]:
        """
        Check Fade strategy specific exits
        """
        current_price = position.get("current_price")
        if not current_price:
            return False, None
        
        # Mean reversion target
        mean_reversion_target = exit_rules.get("mean_reversion_target", 0)
        if mean_reversion_target > 0:
            if current_price <= mean_reversion_target:
                return True, "MEAN_REVERSION"
        
        # Sentiment reversal
        exit_on_sentiment = exit_rules.get("exit_on_sentiment_reversal", False)
        if exit_on_sentiment:
            # TODO: Check sentiment change
            # This would require querying sentiment API
            pass
        
        return False, None
    
    def _check_monte_carlo_exits(
        self,
        position: Dict,
        exit_rules: Dict
    ) -> Tuple[bool, Optional[str]]:
        """
        Check Monte Carlo strategy specific exits
        """
        # Edge disappearance - recalculate edge
        edge_threshold = exit_rules.get("edge_threshold", 0)
        if edge_threshold > 0:
            try:
                # Get signal metadata for original edge
                signal_metadata = position.get("signal_metadata", {})
                if isinstance(signal_metadata, str):
                    signal_metadata = json.loads(signal_metadata)

                original_edge = abs(signal_metadata.get("edge_percent", 0))
                current_price = position.get("current_price", 0)
                mc_probability = signal_metadata.get("mc_probability", 0)

                # Recalculate edge with current price
                if mc_probability and current_price:
                    side = position.get("side", "YES")
                    if side == "YES":
                        current_edge = (mc_probability - current_price) * 100
                    else:
                        current_edge = (current_price - mc_probability) * 100

                    if current_edge < edge_threshold:
                        logger.info(f"MC edge dropped: {current_edge:.1f}% < {edge_threshold}%")
                        return True, "EDGE_DISAPPEARED"
            except Exception as e:
                logger.debug(f"Could not recalculate edge: {e}")

        # Time decay (close if event is near)
        time_decay_days = exit_rules.get("time_decay_days", 0)
        if time_decay_days > 0:
            try:
                signal_metadata = position.get("signal_metadata", {})
                if isinstance(signal_metadata, str):
                    signal_metadata = json.loads(signal_metadata)

                # Check if we have end_date info
                end_date_str = signal_metadata.get("end_date")
                if end_date_str:
                    end_date = datetime.fromisoformat(end_date_str.replace("Z", "+00:00"))
                    days_until = (end_date - datetime.now()).days

                    if days_until <= time_decay_days:
                        # Only exit if position is not profitable
                        pnl_pct = position.get("unrealized_pnl_pct", 0)
                        if pnl_pct < 0:
                            return True, "TIME_DECAY"
            except Exception as e:
                logger.debug(f"Could not check time decay: {e}")

        return False, None

    def _check_volume_spike_exits(
        self,
        position: Dict,
        exit_rules: Dict
    ) -> Tuple[bool, Optional[str]]:
        """
        Check Volume Spike strategy specific exits
        """
        # Exit when volume normalizes
        exit_on_volume_drop = exit_rules.get("exit_on_volume_drop", False)
        if exit_on_volume_drop:
            try:
                from app.services.volume.analyzer import volume_analyzer

                market_id = position.get("market_id")
                if market_id:
                    current_score = volume_analyzer.get_market_volume_score(market_id)

                    # Original entry was based on spike (score > 50)
                    # Exit if volume has normalized (score < 30)
                    if current_score < 30:
                        logger.info(f"Volume normalized for {market_id}: score {current_score}")
                        return True, "VOLUME_NORMALIZED"
            except Exception as e:
                logger.debug(f"Could not check volume: {e}")

        # Time-based exit (volume spikes are usually short-term)
        max_hold_hours = exit_rules.get("max_hold_hours", 0)
        if max_hold_hours > 0:
            opened_at = position.get("opened_at")
            if opened_at:
                if isinstance(opened_at, str):
                    opened_at = datetime.fromisoformat(opened_at)

                hours_held = (datetime.now() - opened_at).total_seconds() / 3600
                if hours_held >= max_hold_hours:
                    return True, "TIME_EXIT"

        return False, None

    def _check_combined_exits(
        self,
        position: Dict,
        exit_rules: Dict
    ) -> Tuple[bool, Optional[str]]:
        """
        Check Combined (Multi-Factor) strategy specific exits

        Re-evaluates the combined score and exits if it dropped significantly.
        """
        # Time-based exit
        max_hold_hours = exit_rules.get("max_hold_hours", 0)
        if max_hold_hours > 0:
            opened_at = position.get("opened_at")
            if opened_at:
                if isinstance(opened_at, str):
                    opened_at = datetime.fromisoformat(opened_at)

                hours_held = (datetime.now() - opened_at).total_seconds() / 3600
                if hours_held >= max_hold_hours:
                    return True, "TIME_EXIT"

        # Re-evaluate combined score (exit if score dropped below threshold)
        try:
            signal_metadata = position.get("signal_metadata", {})
            if isinstance(signal_metadata, str):
                signal_metadata = json.loads(signal_metadata)

            original_score = signal_metadata.get("combined_score", 0)

            # Get current scores
            from app.services.volume.analyzer import volume_analyzer
            from app.services.whale.detector import whale_detector

            market_id = position.get("market_id")
            if market_id:
                current_volume_score = volume_analyzer.get_market_volume_score(market_id)

                # Check if whale activity disappeared
                whale_trades = whale_detector.get_recent_trades(hours=24)
                current_whale_score = 70 if any(t.market_id == market_id for t in whale_trades) else 0

                # Simple recalculation with weights
                current_score = (
                    current_whale_score * 0.30 +
                    current_volume_score * 0.30 +
                    signal_metadata.get("price_score", 20) * 0.20 +
                    signal_metadata.get("quality_score", 20) * 0.20
                )

                # Exit if score dropped by more than 30%
                if original_score > 0 and current_score < original_score * 0.7:
                    logger.info(f"Combined score dropped: {current_score:.0f} vs {original_score:.0f}")
                    return True, "SCORE_DROPPED"
        except Exception as e:
            logger.debug(f"Could not re-evaluate combined score: {e}")

        return False, None
    
    def execute_exit(
        self,
        position_id: int,
        exit_reason: str,
        force_market_order: bool = False
    ) -> bool:
        """
        Execute exit for a position
        
        Args:
            position_id: Position ID
            exit_reason: Reason for exit
            force_market_order: If True, use market order for immediate execution
        
        Returns:
            True if successful
        """
        try:
            # Get position
            position = position_manager.get_position(position_id)
            if not position:
                logger.error(f"Position {position_id} not found")
                return False
            
            # Determine exit side (opposite of entry)
            entry_side = position["side"]
            exit_side = "SELL" if entry_side == "YES" else "BUY"
            
            # Get current price or use market order
            market_id = position["market_id"]
            quantity = position["quantity"]
            
            if force_market_order:
                # Use market order for immediate execution
                result = executor.create_market_order(
                    token_id=market_id,
                    side=exit_side,
                    amount=quantity
                )
            else:
                # Use limit order at current price
                current_price = position.get("current_price")
                if not current_price:
                    current_price = executor.get_market_price(market_id)
                
                if not current_price:
                    logger.error(f"Cannot get price for {market_id}")
                    return False
                
                result = executor.create_limit_order(
                    token_id=market_id,
                    side=exit_side,
                    amount=quantity,
                    price=current_price
                )
            
            # Check if order was successful
            if result.get("status") in ["FILLED", "PENDING"]:
                exit_price = result.get("fill_price") or result.get("price")
                
                # Close position in database
                position_manager.close_position(
                    position_id=position_id,
                    exit_price=exit_price,
                    exit_reason=exit_reason
                )
                
                logger.info(f"Position {position_id} exited: {exit_reason}")
                return True
            else:
                logger.error(f"Failed to exit position {position_id}: {result.get('error')}")
                return False
                
        except Exception as e:
            logger.error(f"Failed to execute exit for position {position_id}: {e}")
            return False
    
    def check_all_positions(self):
        """
        Check all open positions for exit conditions.
        Called periodically by bot engine.

        Checks:
        1. Standard exits (TP, SL, trailing)
        2. Strategy-specific exits
        3. Dynamic exits (partial TP, breakeven, reversal)
        """
        positions = position_manager.get_open_positions()

        for position in positions:
            try:
                position_id = position["id"]

                # 1. Check standard and strategy-specific exits
                should_exit, exit_reason = self.check_exit_conditions(position)

                if should_exit:
                    logger.info(f"Exit condition met for position {position_id}: {exit_reason}")
                    self.execute_exit(position_id, exit_reason)
                    continue

                # 2. Check dynamic exits
                dynamic_decision = self.check_dynamic_exits(position)

                if dynamic_decision.should_exit:
                    if dynamic_decision.exit_quantity_pct < 1.0:
                        # Partial exit
                        self.execute_partial_exit(
                            position_id,
                            dynamic_decision.exit_quantity_pct,
                            dynamic_decision.reason
                        )
                    else:
                        # Full exit
                        self.execute_exit(position_id, dynamic_decision.reason)

                elif dynamic_decision.update_stop is not None:
                    # Update stop loss level
                    self.update_position_stop(position_id, dynamic_decision.update_stop)

            except Exception as e:
                logger.error(f"Failed to check position {position['id']}: {e}")
    
    def _get_strategy_config(self, strategy_name: str) -> Optional[Dict]:
        """Get strategy configuration from database"""
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT * FROM strategy_configs
                    WHERE strategy_name = ?
                """, (strategy_name,))
                
                row = cursor.fetchone()
                return dict(row) if row else None
                
        except Exception as e:
            logger.error(f"Failed to get strategy config: {e}")
            return None


# Singleton instance
exit_manager = ExitManager()
