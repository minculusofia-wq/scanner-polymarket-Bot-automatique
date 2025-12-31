"""
Trading Bot Engine - Main orchestrator for automated trading

Responsibilities:
- Orchestrate all trading components
- Run scanning loop for all strategies
- Process signals and execute trades
- Monitor positions and manage exits
- Handle circuit breakers and risk limits

Advanced Features:
- Confluence detection (multi-strategy agreement)
- Smart position sizing (dynamic size based on multiple factors)
- Market regime detection (adjust strategies based on conditions)
- Entry optimization (validate entry conditions)
- Strategy performance tracking (adaptive weights)
"""
import asyncio
import json
from enum import Enum
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta
from app.core.database import db
from app.core.logger import get_logger
from app.core.defaults import (
    ALL_STRATEGIES, DEFAULT_STRATEGY_CONFIGS,
    CONFLUENCE_SETTINGS, SMART_SIZING_SETTINGS,
    MARKET_REGIME_SETTINGS, ENTRY_OPTIMIZER_SETTINGS,
    DYNAMIC_EXIT_SETTINGS, PERFORMANCE_TRACKING_SETTINGS
)
from app.services.trading.executor import executor
from app.services.trading.risk_manager import risk_manager
from app.services.trading.position_manager import position_manager
from app.services.trading.exit_manager import exit_manager
from app.services.trading.signal_scanner import signal_scanner, TradingSignal

# Advanced trading modules
from app.services.trading.confluence_detector import confluence_detector, ConfluenceSignal
from app.services.trading.smart_sizer import smart_sizer, SizingResult
from app.services.trading.market_regime import regime_detector, MarketRegime
from app.services.trading.entry_optimizer import entry_optimizer
from app.services.trading.strategy_performance import strategy_tracker

logger = get_logger(__name__)


class BotState(Enum):
    """Bot states"""
    STOPPED = "STOPPED"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"


class BotMode(Enum):
    """Bot operation modes"""
    PAUSED = "PAUSED"          # No scanning, no trading
    SEMI_AUTO = "SEMI_AUTO"    # Scan and display signals, require manual approval
    FULL_AUTO = "FULL_AUTO"    # Fully automated scanning and trading


class TradingBotEngine:
    """
    Main trading bot engine

    Architecture:
    - Signal Scanner: Scans all enabled strategies for opportunities
    - Risk Manager: Validates trades and calculates position sizes
    - Executor: Places orders on Polymarket
    - Position Manager: Tracks open positions and P&L
    - Exit Manager: Handles automatic exits (TP/SL/Trailing)
    """

    def __init__(self):
        self.state = BotState.STOPPED
        self.mode = BotMode.PAUSED
        self.settings = {}
        self._monitoring_task: Optional[asyncio.Task] = None
        self._scanning_task: Optional[asyncio.Task] = None
        self._regime_task: Optional[asyncio.Task] = None
        self._last_scan_time: Optional[datetime] = None
        self._pending_signals: List[TradingSignal] = []
        self._current_regime: Optional[MarketRegime] = None
        self._regime_multiplier: float = 1.0

        # Advanced feature flags (loaded from settings)
        self._confluence_enabled = CONFLUENCE_SETTINGS.get("enabled", True)
        self._smart_sizing_enabled = SMART_SIZING_SETTINGS.get("enabled", True)
        self._regime_enabled = MARKET_REGIME_SETTINGS.get("enabled", True)
        self._entry_optimizer_enabled = ENTRY_OPTIMIZER_SETTINGS.get("enabled", True)

        self._scan_stats = {
            "total_scans": 0,
            "signals_found": 0,
            "confluence_signals": 0,
            "trades_executed": 0,
            "trades_blocked": 0,
            "last_scan": None,
            "current_regime": None
        }

    async def start(self) -> bool:
        """
        Start the trading bot

        Returns:
            True if started successfully
        """
        if self.state == BotState.RUNNING:
            logger.warning("Bot is already running")
            return False

        try:
            # Load settings
            self._load_settings()

            # Check if bot is enabled
            if not self.settings.get("bot", {}).get("bot_enabled"):
                logger.error("Bot is disabled in settings")
                return False

            # Get mode
            mode_str = self.settings.get("bot", {}).get("mode", "PAUSED")
            self.mode = BotMode[mode_str] if mode_str in BotMode.__members__ else BotMode.PAUSED

            # Initialize executor (only for FULL_AUTO mode)
            if self.mode == BotMode.FULL_AUTO:
                if not executor.is_ready():
                    if not executor.initialize():
                        logger.warning("Executor not initialized - running in SEMI_AUTO mode")
                        self.mode = BotMode.SEMI_AUTO

            # Start background tasks
            self._monitoring_task = asyncio.create_task(self._monitoring_loop())
            self._scanning_task = asyncio.create_task(self._scanning_loop())

            # Start regime detection loop if enabled
            if self._regime_enabled:
                self._regime_task = asyncio.create_task(self._regime_update_loop())

            # Initial regime detection
            if self._regime_enabled:
                try:
                    regime_state = await regime_detector.detect_regime()
                    self._current_regime = regime_state.regime
                    self._regime_multiplier = regime_state.size_multiplier
                    self._scan_stats["current_regime"] = regime_state.regime.value
                    logger.info(f"📊 Initial market regime: {regime_state.regime.value}")
                except Exception as e:
                    logger.warning(f"Could not detect initial regime: {e}")

            self.state = BotState.RUNNING
            logger.info(f"🚀 Trading bot started in {self.mode.value} mode")
            return True

        except Exception as e:
            logger.error(f"Failed to start bot: {e}")
            return False

    async def stop(self):
        """Stop the trading bot"""
        if self.state == BotState.STOPPED:
            return

        logger.info("Stopping trading bot...")

        # Cancel background tasks
        for task in [self._monitoring_task, self._scanning_task, self._regime_task]:
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

        self.state = BotState.STOPPED
        logger.info("🛑 Trading bot stopped")

    async def pause(self):
        """Pause the trading bot (keeps positions but stops new trades)"""
        if self.state != BotState.RUNNING:
            return

        self.state = BotState.PAUSED
        logger.info("⏸️ Trading bot paused")

    async def resume(self):
        """Resume the trading bot"""
        if self.state != BotState.PAUSED:
            return

        self.state = BotState.RUNNING
        logger.info("▶️ Trading bot resumed")

    async def scan_now(self) -> List[Dict]:
        """
        Trigger an immediate scan of all enabled strategies.

        Returns:
            List of signals found
        """
        try:
            signals = await self._run_scan()
            return [s.to_dict() for s in signals]
        except Exception as e:
            logger.error(f"Manual scan failed: {e}")
            return []

    async def _scanning_loop(self):
        """
        Background loop to scan for trading opportunities.
        Interval is configurable via settings.
        """
        while True:
            try:
                # Get scan interval from settings
                scan_interval = self.settings.get("bot", {}).get("scan_interval_seconds", 60)
                await asyncio.sleep(scan_interval)

                if self.state != BotState.RUNNING:
                    continue

                if self.mode == BotMode.PAUSED:
                    continue

                # Run scan
                signals = await self._run_scan()

                if signals:
                    if self.mode == BotMode.FULL_AUTO:
                        # Auto-execute signals
                        for signal in signals:
                            await self._process_signal(signal)
                    else:
                        # Store for manual review (SEMI_AUTO)
                        self._pending_signals = signals
                        logger.info(f"📋 {len(signals)} signals pending approval")

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in scanning loop: {e}")

    async def _run_scan(self) -> List[TradingSignal]:
        """
        Run a full scan across all enabled strategies.

        Features:
        - Scans all enabled strategies
        - Applies confluence detection (multi-strategy agreement)
        - Applies market regime adjustments
        - Filters by confidence level

        Returns:
            List of trading signals (with confluence signals prioritized)
        """
        try:
            # Reload settings
            self._load_settings()

            # Get enabled strategies
            enabled_strategies = self._get_enabled_strategies()

            if not enabled_strategies:
                logger.debug("No strategies enabled")
                return []

            # Get strategy configs
            strategy_configs = self.settings.get("strategies", {})

            # Run scan
            logger.info(f"🔍 Scanning {len(enabled_strategies)} strategies...")
            raw_signals = await signal_scanner.scan_all_strategies(
                enabled_strategies=enabled_strategies,
                strategy_configs=strategy_configs
            )

            # Apply confluence detection if enabled
            signals = raw_signals
            confluence_count = 0

            if self._confluence_enabled and len(raw_signals) > 0:
                confluence_signals, isolated_signals = confluence_detector.detect_confluence(
                    raw_signals,
                    min_strategies=CONFLUENCE_SETTINGS.get("min_strategies", 2)
                )

                confluence_count = len(confluence_signals)

                # Merge confluence and isolated signals
                signals = confluence_detector.merge_signals(
                    confluence_signals,
                    isolated_signals,
                    include_isolated=CONFLUENCE_SETTINGS.get("include_isolated_signals", True),
                    min_isolated_score=CONFLUENCE_SETTINGS.get("min_isolated_score", 60.0)
                )

                if confluence_count > 0:
                    logger.info(f"🎯 {confluence_count} confluence signals detected")

            # Apply market regime adjustments to signal scores
            if self._regime_enabled and self._current_regime:
                signals = self._apply_regime_adjustments(signals)

            # Filter by minimum confidence
            min_confidence = self.settings.get("bot", {}).get("min_confidence", "LOW")
            signals = self._filter_by_confidence(signals, min_confidence)

            # Update stats
            self._scan_stats["total_scans"] += 1
            self._scan_stats["signals_found"] += len(signals)
            self._scan_stats["confluence_signals"] += confluence_count
            self._scan_stats["last_scan"] = datetime.utcnow().isoformat()
            self._scan_stats["current_regime"] = self._current_regime.value if self._current_regime else None
            self._last_scan_time = datetime.utcnow()

            if signals:
                logger.info(f"✨ Found {len(signals)} signals (regime: {self._current_regime.value if self._current_regime else 'N/A'})")
                for sig in signals[:5]:  # Log top 5
                    logger.info(f"  - {sig.strategy}: {sig.market_question[:50]}... ({sig.confidence}, score: {sig.score:.0f})")

            return signals

        except Exception as e:
            logger.error(f"Scan error: {e}")
            return []

    def _apply_regime_adjustments(self, signals: List[TradingSignal]) -> List[TradingSignal]:
        """
        Adjust signal scores based on current market regime.

        Some strategies perform better in certain regimes.
        """
        if not self._current_regime:
            return signals

        regime_weights = MARKET_REGIME_SETTINGS.get("regime_strategy_weights", {}).get(
            self._current_regime.value, {}
        )

        adjusted_signals = []
        for signal in signals:
            # Get regime weight for this strategy
            weight = regime_weights.get(signal.strategy, 1.0)

            # Adjust score
            adjusted_score = signal.score * weight

            # Create new signal with adjusted score
            adjusted_signal = TradingSignal(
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
                    "original_score": signal.score,
                    "regime_weight": weight,
                    "regime": self._current_regime.value
                },
                timestamp=signal.timestamp
            )
            adjusted_signals.append(adjusted_signal)

        # Re-sort by adjusted score
        adjusted_signals.sort(key=lambda s: s.score, reverse=True)
        return adjusted_signals

    def _get_enabled_strategies(self) -> List[str]:
        """Get list of enabled strategy names."""
        enabled = []
        strategies = self.settings.get("strategies", {})

        for name in ALL_STRATEGIES:
            config = strategies.get(name, {})
            if config.get("enabled"):
                enabled.append(name)

        return enabled

    def _filter_by_confidence(
        self,
        signals: List[TradingSignal],
        min_confidence: str
    ) -> List[TradingSignal]:
        """Filter signals by minimum confidence level."""
        confidence_order = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}
        min_level = confidence_order.get(min_confidence, 0)

        return [
            s for s in signals
            if confidence_order.get(s.confidence, 0) >= min_level
        ]

    async def _process_signal(self, signal: TradingSignal) -> bool:
        """
        Process a trading signal from the scanner.

        Features:
        - Entry optimization (validates entry conditions)
        - Smart position sizing (dynamic size based on factors)
        - Risk validation

        Args:
            signal: TradingSignal object

        Returns:
            True if trade was executed
        """
        if self.state != BotState.RUNNING:
            return False

        try:
            strategy_name = signal.strategy
            market_id = signal.market_id
            side = signal.side
            price = signal.price
            market_question = signal.market_question

            if not market_id or not strategy_name:
                logger.warning("Invalid signal: missing market_id or strategy")
                return False

            # Check if strategy allows this signal
            strategy_config = self.settings.get("strategies", {}).get(strategy_name, {})
            if not signal_scanner.filter_by_config(signal, strategy_config):
                return False

            # Get market data for entry optimization and sizing
            market_data = signal.metadata.copy() if signal.metadata else {}
            market_data["market_id"] = market_id

            # Entry optimization check
            if self._entry_optimizer_enabled:
                entry_result = entry_optimizer.should_enter(
                    signal=signal.to_dict(),
                    market_data=market_data
                )

                if not entry_result.can_enter:
                    logger.info(
                        f"⏳ Entry blocked for {strategy_name}: {entry_result.recommendation}"
                    )
                    self._scan_stats["trades_blocked"] += 1
                    return False

            # Calculate position size using smart sizer
            if self._smart_sizing_enabled:
                portfolio_value = self.settings.get("bot", {}).get("total_capital", 1000)

                sizing_result = smart_sizer.calculate_size(
                    signal=signal.to_dict(),
                    strategy_config=strategy_config,
                    market_data=market_data,
                    portfolio_value=portfolio_value,
                    regime_multiplier=self._regime_multiplier
                )

                position_size = sizing_result.final_amount
                logger.debug(f"Smart sizing: {sizing_result.reason}")
            else:
                # Fallback to basic sizing
                position_size = risk_manager.calculate_position_size(
                    strategy_name=strategy_name,
                    signal=signal.to_dict(),
                    entry_price=price
                )

            if position_size <= 0:
                logger.debug(f"Position size is 0 for {strategy_name} - skipping")
                return False

            # Validate trade with risk manager
            is_valid, error_msg = risk_manager.validate_trade(
                strategy_name=strategy_name,
                market_id=market_id,
                amount=position_size
            )

            if not is_valid:
                logger.warning(f"Trade validation failed: {error_msg}")
                self._scan_stats["trades_blocked"] += 1
                return False

            # Execute trade
            success = await self._execute_trade(
                strategy_name=strategy_name,
                market_id=market_id,
                market_question=market_question,
                side=side,
                price=price,
                amount=position_size,
                signal_metadata={
                    **signal.metadata,
                    "regime": self._current_regime.value if self._current_regime else None,
                    "smart_sizing": self._smart_sizing_enabled
                }
            )

            if success:
                self._scan_stats["trades_executed"] += 1

            return success

        except Exception as e:
            logger.error(f"Failed to process signal: {e}")
            return False

    async def process_signal(self, signal: Dict) -> bool:
        """
        Process a trading signal from external source (API).

        Args:
            signal: Signal dict with strategy, market_id, side, price, etc.

        Returns:
            True if trade was executed
        """
        if self.state != BotState.RUNNING:
            return False

        try:
            strategy_name = signal.get("strategy", "").upper()
            market_id = signal.get("market_id")
            side = signal.get("side", "YES")
            price = signal.get("price", 0.5)
            market_question = signal.get("market_question", "")

            if not market_id or not strategy_name:
                logger.warning("Invalid signal: missing market_id or strategy")
                return False

            # Reload settings (in case user changed them)
            risk_manager.load_settings()

            # Calculate position size
            position_size = risk_manager.calculate_position_size(
                strategy_name=strategy_name,
                signal=signal,
                entry_price=price
            )

            if position_size <= 0:
                logger.debug(f"Position size is 0 for {strategy_name} - skipping")
                return False

            # Validate trade
            is_valid, error_msg = risk_manager.validate_trade(
                strategy_name=strategy_name,
                market_id=market_id,
                amount=position_size
            )

            if not is_valid:
                logger.warning(f"Trade validation failed: {error_msg}")
                return False

            # Execute trade
            return await self._execute_trade(
                strategy_name=strategy_name,
                market_id=market_id,
                market_question=market_question,
                side=side,
                price=price,
                amount=position_size
            )

        except Exception as e:
            logger.error(f"Failed to process signal: {e}")
            return False

    async def _execute_trade(
        self,
        strategy_name: str,
        market_id: str,
        market_question: str,
        side: str,
        price: float,
        amount: float,
        signal_metadata: Optional[Dict] = None
    ) -> bool:
        """
        Execute a trade.

        Returns:
            True if successful
        """
        try:
            # Calculate quantity (shares)
            quantity = amount / price

            # Create trade record
            trade_id = self._create_trade_record(
                strategy_name=strategy_name,
                market_id=market_id,
                market_question=market_question,
                side=side,
                entry_price=price,
                quantity=quantity,
                total_cost=amount,
                signal_metadata=signal_metadata
            )

            if not trade_id:
                logger.error("Failed to create trade record")
                return False

            # Place order
            result = executor.create_limit_order(
                token_id=market_id,
                side="BUY" if side == "YES" else "SELL",
                amount=quantity,
                price=price
            )

            # Update trade status
            if result.get("status") == "FILLED":
                self._update_trade_status(trade_id, "FILLED", result.get("order_id"), result.get("tx_hash"))

                # Create position
                self._create_position(
                    trade_id=trade_id,
                    strategy_name=strategy_name,
                    market_id=market_id,
                    market_question=market_question,
                    side=side,
                    entry_price=price,
                    quantity=quantity
                )

                logger.info(f"✅ Trade executed: {strategy_name} {side} {market_question[:50]}...")
                return True

            elif result.get("status") == "PENDING":
                self._update_trade_status(trade_id, "PENDING", result.get("order_id"))
                logger.info(f"⏳ Trade pending: {strategy_name} {side} {market_question[:50]}...")
                return True

            else:
                error_msg = result.get("error", "Unknown error")
                self._update_trade_status(trade_id, "FAILED", error_message=error_msg)
                logger.error(f"❌ Trade failed: {error_msg}")
                return False

        except Exception as e:
            logger.error(f"Failed to execute trade: {e}")
            return False

    async def _regime_update_loop(self):
        """
        Background loop to update market regime detection.
        Runs at configured interval (default 30 min).
        """
        interval_minutes = MARKET_REGIME_SETTINGS.get("update_interval_minutes", 30)

        while True:
            try:
                await asyncio.sleep(interval_minutes * 60)

                if self.state != BotState.RUNNING:
                    continue

                # Update regime detection
                regime_state = await regime_detector.detect_regime(force_update=True)
                self._current_regime = regime_state.regime
                self._regime_multiplier = regime_state.size_multiplier
                self._scan_stats["current_regime"] = regime_state.regime.value

                logger.info(
                    f"📊 Market regime updated: {regime_state.regime.value} "
                    f"(confidence: {regime_state.confidence:.0f}%)"
                )

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in regime update loop: {e}")

    async def _monitoring_loop(self):
        """
        Background loop to monitor positions and check exits.
        Runs every 10 seconds.
        """
        while True:
            try:
                await asyncio.sleep(10)

                if self.state != BotState.RUNNING:
                    continue

                # Update all position prices
                position_manager.update_all_positions()

                # Check exit conditions (including dynamic exits)
                exit_manager.check_all_positions()

                # Check circuit breaker
                should_stop, reason = risk_manager.check_circuit_breaker()
                if should_stop:
                    logger.warning(f"🚨 Circuit breaker triggered: {reason}")
                    await self.stop()

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in monitoring loop: {e}")

    def _load_settings(self):
        """Load bot settings from database"""
        risk_manager.load_settings()
        self.settings = risk_manager.settings

        # Update mode
        mode_str = self.settings.get("bot", {}).get("mode", "PAUSED")
        if mode_str in BotMode.__members__:
            self.mode = BotMode[mode_str]

    def _create_trade_record(
        self,
        strategy_name: str,
        market_id: str,
        market_question: str,
        side: str,
        entry_price: float,
        quantity: float,
        total_cost: float,
        signal_metadata: Optional[Dict] = None
    ) -> int:
        """Create trade record in database"""
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT INTO trades
                    (strategy_name, market_id, market_question, side, entry_price, quantity, total_cost, status, signal_metadata)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
                """, (
                    strategy_name, market_id, market_question, side,
                    entry_price, quantity, total_cost,
                    json.dumps(signal_metadata) if signal_metadata else None
                ))

                return cursor.lastrowid
        except Exception as e:
            logger.error(f"Failed to create trade record: {e}")
            return 0

    def _update_trade_status(
        self,
        trade_id: int,
        status: str,
        order_id: Optional[str] = None,
        tx_hash: Optional[str] = None,
        error_message: Optional[str] = None
    ):
        """Update trade status"""
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    UPDATE trades
                    SET status = ?, order_id = ?, tx_hash = ?, error_message = ?
                    WHERE id = ?
                """, (status, order_id, tx_hash, error_message, trade_id))
        except Exception as e:
            logger.error(f"Failed to update trade status: {e}")

    def _create_position(
        self,
        trade_id: int,
        strategy_name: str,
        market_id: str,
        market_question: str,
        side: str,
        entry_price: float,
        quantity: float
    ):
        """Create position from trade"""
        try:
            # Get exit rules from strategy config
            strategy = self.settings.get("strategies", {}).get(strategy_name, {})
            exit_rules = strategy.get("exit_rules", {})

            if isinstance(exit_rules, str):
                exit_rules = json.loads(exit_rules)

            # Calculate stop loss and take profit prices
            stop_loss = None
            take_profit = None
            trailing_stop_pct = None

            stop_loss_pct = exit_rules.get("stop_loss_pct", 0)
            take_profit_pct = exit_rules.get("take_profit_pct", 0)

            if stop_loss_pct > 0:
                stop_loss = entry_price * (1 - stop_loss_pct / 100)

            if take_profit_pct > 0:
                take_profit = entry_price * (1 + take_profit_pct / 100)

            if exit_rules.get("trailing_stop_enabled"):
                trailing_stop_pct = exit_rules.get("trailing_stop_pct", 0)

            # Create position
            position_manager.create_position(
                trade_id=trade_id,
                strategy_name=strategy_name,
                market_id=market_id,
                market_question=market_question,
                side=side,
                entry_price=entry_price,
                quantity=quantity,
                stop_loss=stop_loss,
                take_profit=take_profit,
                trailing_stop_pct=trailing_stop_pct
            )

        except Exception as e:
            logger.error(f"Failed to create position: {e}")

    def get_status(self) -> Dict:
        """Get bot status including advanced features state."""
        return {
            "state": self.state.value,
            "mode": self.mode.value,
            "running": self.state == BotState.RUNNING,
            "open_positions": position_manager.get_position_count(),
            "total_capital": self.settings.get("bot", {}).get("total_capital", 0),
            "executor_ready": executor.is_ready(),
            "enabled_strategies": self._get_enabled_strategies(),
            "scan_stats": self._scan_stats,
            "last_scan": self._last_scan_time.isoformat() if self._last_scan_time else None,
            "pending_signals": len(self._pending_signals),
            # Advanced features state
            "advanced_features": {
                "confluence_enabled": self._confluence_enabled,
                "smart_sizing_enabled": self._smart_sizing_enabled,
                "regime_detection_enabled": self._regime_enabled,
                "entry_optimizer_enabled": self._entry_optimizer_enabled,
                "current_regime": self._current_regime.value if self._current_regime else None,
                "regime_size_multiplier": self._regime_multiplier
            }
        }

    def get_strategy_performance(self, days: int = 30) -> Dict:
        """Get performance summary for all strategies."""
        return strategy_tracker.get_all_strategies_summary(days)

    def get_regime_state(self) -> Optional[Dict]:
        """Get current market regime state."""
        if not self._regime_enabled:
            return None
        regime_state = regime_detector._current_regime
        return regime_state.to_dict() if regime_state else None

    def get_pending_signals(self) -> List[Dict]:
        """Get pending signals awaiting manual approval (SEMI_AUTO mode)."""
        return [s.to_dict() for s in self._pending_signals]

    def clear_pending_signals(self):
        """Clear pending signals."""
        self._pending_signals = []

    async def approve_signal(self, market_id: str) -> bool:
        """
        Approve a pending signal for execution (SEMI_AUTO mode).

        Args:
            market_id: Market ID of the signal to approve

        Returns:
            True if signal was approved and executed
        """
        signal = next((s for s in self._pending_signals if s.market_id == market_id), None)
        if not signal:
            return False

        # Remove from pending
        self._pending_signals = [s for s in self._pending_signals if s.market_id != market_id]

        # Execute
        return await self._process_signal(signal)

    async def reject_signal(self, market_id: str) -> bool:
        """
        Reject a pending signal (SEMI_AUTO mode).

        Args:
            market_id: Market ID of the signal to reject

        Returns:
            True if signal was found and rejected
        """
        before_count = len(self._pending_signals)
        self._pending_signals = [s for s in self._pending_signals if s.market_id != market_id]
        return len(self._pending_signals) < before_count


# Singleton instance
bot_engine = TradingBotEngine()
