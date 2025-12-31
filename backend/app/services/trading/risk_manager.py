"""
Risk Manager - Handles position sizing, diversification, and circuit breaker
"""
import json
from typing import Dict, Optional, Tuple
from datetime import datetime, timedelta
from app.core.database import db
from app.core.logger import get_logger

logger = get_logger(__name__)


class RiskManager:
    """
    Manages risk for the trading bot
    - Position sizing (Fixed, Percentage, Kelly)
    - Diversification limits
    - Circuit breaker triggers
    """
    
    def __init__(self):
        self.settings = {}
        self.load_settings()
    
    def load_settings(self):
        """Load bot and risk settings from database"""
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                
                # Load bot settings
                cursor.execute("SELECT * FROM bot_settings WHERE id = 1")
                bot_row = cursor.fetchone()
                
                if bot_row:
                    self.settings["bot"] = dict(bot_row)
                else:
                    self.settings["bot"] = {
                        "total_capital": 0.0,
                        "max_daily_loss_pct": 0.0,
                        "max_positions": 0,
                        "max_exposure_pct": 0.0
                    }
                
                # Load strategy configs
                cursor.execute("SELECT * FROM strategy_configs")
                strategies = cursor.fetchall()
                
                self.settings["strategies"] = {}
                for row in strategies:
                    strategy_dict = dict(row)
                    strategy_name = strategy_dict["strategy_name"]
                    self.settings["strategies"][strategy_name] = strategy_dict
                    
        except Exception as e:
            logger.error(f"Failed to load risk settings: {e}")
            self.settings = {"bot": {}, "strategies": {}}
    
    def validate_trade(
        self,
        strategy_name: str,
        market_id: str,
        amount: float
    ) -> Tuple[bool, Optional[str]]:
        """
        Validate if a trade can be executed
        
        Returns:
            (is_valid, error_message)
        """
        # Check if bot is enabled
        if not self.settings.get("bot", {}).get("bot_enabled"):
            return False, "Bot is disabled"
        
        # Check if strategy is enabled
        strategy = self.settings.get("strategies", {}).get(strategy_name, {})
        if not strategy.get("enabled"):
            return False, f"Strategy {strategy_name} is disabled"
        
        # Check capital availability
        total_capital = self.settings["bot"].get("total_capital", 0)
        if total_capital <= 0:
            return False, "No capital allocated"
        
        # Get current exposure
        current_exposure = self._get_current_exposure()
        
        # Check max positions
        max_positions = self.settings["bot"].get("max_positions", 0)
        if max_positions > 0:
            open_positions = self._get_open_positions_count()
            if open_positions >= max_positions:
                return False, f"Max positions reached ({max_positions})"
        
        # Check max exposure
        max_exposure_pct = self.settings["bot"].get("max_exposure_pct", 0)
        if max_exposure_pct > 0:
            new_exposure_pct = ((current_exposure + amount) / total_capital) * 100
            if new_exposure_pct > max_exposure_pct:
                return False, f"Max exposure exceeded ({max_exposure_pct}%)"
        
        # Check daily loss limit
        daily_pnl = self._get_daily_pnl()
        max_daily_loss_pct = self.settings["bot"].get("max_daily_loss_pct", 0)
        if max_daily_loss_pct > 0:
            daily_loss_pct = (daily_pnl / total_capital) * 100
            if daily_loss_pct < -max_daily_loss_pct:
                self._trigger_circuit_breaker("DAILY_LOSS", daily_loss_pct, max_daily_loss_pct)
                return False, f"Daily loss limit reached ({daily_loss_pct:.2f}%)"
        
        # Check strategy capital
        strategy_capital = strategy.get("capital_allocated", 0)
        if strategy_capital <= 0:
            return False, f"No capital allocated to {strategy_name}"
        
        strategy_exposure = self._get_strategy_exposure(strategy_name)
        if strategy_exposure + amount > strategy_capital:
            return False, f"Strategy capital exceeded ({strategy_capital} USDC)"
        
        return True, None
    
    def calculate_position_size(
        self,
        strategy_name: str,
        signal: Dict,
        entry_price: float
    ) -> float:
        """
        Calculate position size based on strategy settings
        
        Returns:
            Position size in USDC
        """
        strategy = self.settings.get("strategies", {}).get(strategy_name, {})
        
        if not strategy:
            return 0.0
        
        # Get position sizing config
        position_sizing = strategy.get("position_sizing", {})
        if isinstance(position_sizing, str):
            position_sizing = json.loads(position_sizing)
        
        sizing_type = position_sizing.get("type", "FIXED_AMOUNT")
        
        if sizing_type == "FIXED_AMOUNT":
            amount = position_sizing.get("amount", 0.0)
            
        elif sizing_type == "PERCENTAGE":
            capital = strategy.get("capital_allocated", 0.0)
            percentage = position_sizing.get("percentage", 0.0)
            amount = (capital * percentage) / 100
            
        elif sizing_type == "KELLY":
            # Kelly Criterion: f = (bp - q) / b
            # where b = odds, p = win probability, q = 1-p
            # Simplified: use edge as proxy for Kelly fraction
            kelly_fraction = position_sizing.get("kelly_fraction", 0.25)
            capital = strategy.get("capital_allocated", 0.0)
            
            # Conservative Kelly (quarter Kelly)
            amount = capital * kelly_fraction
            
        else:
            amount = 0.0
        
        # Apply max per market limit
        max_per_market = position_sizing.get("max_per_market", 0.0)
        if max_per_market > 0:
            amount = min(amount, max_per_market)
        
        return amount
    
    def _get_current_exposure(self) -> float:
        """Get total current exposure (sum of open positions)"""
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT SUM(quantity * entry_price) as total_exposure
                    FROM positions
                    WHERE status = 'OPEN'
                """)
                result = cursor.fetchone()
                return result["total_exposure"] if result["total_exposure"] else 0.0
        except Exception as e:
            logger.error(f"Failed to get current exposure: {e}")
            return 0.0
    
    def _get_open_positions_count(self) -> int:
        """Get count of open positions"""
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT COUNT(*) as count FROM positions WHERE status = 'OPEN'")
                result = cursor.fetchone()
                return result["count"] if result else 0
        except Exception as e:
            logger.error(f"Failed to get open positions count: {e}")
            return 0
    
    def _get_strategy_exposure(self, strategy_name: str) -> float:
        """Get current exposure for a specific strategy"""
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT SUM(quantity * entry_price) as exposure
                    FROM positions
                    WHERE status = 'OPEN' AND strategy_name = ?
                """, (strategy_name,))
                result = cursor.fetchone()
                return result["exposure"] if result["exposure"] else 0.0
        except Exception as e:
            logger.error(f"Failed to get strategy exposure: {e}")
            return 0.0
    
    def _get_daily_pnl(self) -> float:
        """Get today's realized P&L"""
        try:
            today = datetime.now().date()
            with db._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT SUM(realized_pnl) as daily_pnl
                    FROM positions
                    WHERE DATE(closed_at) = ? AND status = 'CLOSED'
                """, (today,))
                result = cursor.fetchone()
                return result["daily_pnl"] if result["daily_pnl"] else 0.0
        except Exception as e:
            logger.error(f"Failed to get daily P&L: {e}")
            return 0.0
    
    def _trigger_circuit_breaker(
        self,
        reason: str,
        trigger_value: float,
        threshold_value: float
    ):
        """
        Trigger circuit breaker and log event
        """
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT INTO circuit_breaker_events
                    (trigger_reason, trigger_value, threshold_value, action_taken)
                    VALUES (?, ?, ?, ?)
                """, (reason, trigger_value, threshold_value, "STOP_BOT"))
                
            logger.warning(f"Circuit breaker triggered: {reason} ({trigger_value} vs {threshold_value})")
            
        except Exception as e:
            logger.error(f"Failed to log circuit breaker event: {e}")
    
    def check_circuit_breaker(self) -> Tuple[bool, Optional[str]]:
        """
        Check if circuit breaker should be triggered
        
        Returns:
            (should_stop, reason)
        """
        # Check daily loss
        total_capital = self.settings["bot"].get("total_capital", 0)
        if total_capital > 0:
            daily_pnl = self._get_daily_pnl()
            max_daily_loss_pct = self.settings["bot"].get("max_daily_loss_pct", 0)
            
            if max_daily_loss_pct > 0:
                daily_loss_pct = (daily_pnl / total_capital) * 100
                if daily_loss_pct < -max_daily_loss_pct:
                    return True, f"Daily loss limit exceeded: {daily_loss_pct:.2f}%"
        
        # Check consecutive losses
        consecutive_losses = self._get_consecutive_losses()
        # TODO: Add max_consecutive_losses to settings
        max_consecutive = 5  # Hardcoded for now
        if consecutive_losses >= max_consecutive:
            return True, f"Consecutive losses: {consecutive_losses}"
        
        return False, None
    
    def _get_consecutive_losses(self) -> int:
        """Get count of consecutive losing trades"""
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT realized_pnl
                    FROM positions
                    WHERE status = 'CLOSED'
                    ORDER BY closed_at DESC
                    LIMIT 10
                """)
                results = cursor.fetchall()
                
                consecutive = 0
                for row in results:
                    if row["realized_pnl"] and row["realized_pnl"] < 0:
                        consecutive += 1
                    else:
                        break
                
                return consecutive
                
        except Exception as e:
            logger.error(f"Failed to get consecutive losses: {e}")
            return 0


# Singleton instance
risk_manager = RiskManager()
