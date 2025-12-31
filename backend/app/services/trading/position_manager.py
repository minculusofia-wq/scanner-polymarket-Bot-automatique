"""
Position Manager - Tracks and updates open positions in real-time
"""
import json
from typing import Dict, List, Optional
from datetime import datetime
from app.core.database import db
from app.core.logger import get_logger
from app.services.trading.executor import executor

logger = get_logger(__name__)


class PositionManager:
    """
    Manages open positions:
    - Real-time price updates
    - P&L calculation
    - Highest price tracking (for trailing stop)
    - Position status updates
    """
    
    def __init__(self):
        self.positions_cache: Dict[int, Dict] = {}
    
    def create_position(
        self,
        trade_id: int,
        strategy_name: str,
        market_id: str,
        market_question: str,
        side: str,
        entry_price: float,
        quantity: float,
        stop_loss: Optional[float] = None,
        take_profit: Optional[float] = None,
        trailing_stop_pct: Optional[float] = None
    ) -> int:
        """
        Create a new position in database
        
        Returns:
            Position ID
        """
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT INTO positions
                    (trade_id, strategy_name, market_id, market_question, side,
                     entry_price, current_price, quantity, stop_loss, take_profit,
                     trailing_stop_pct, highest_price, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN')
                """, (
                    trade_id, strategy_name, market_id, market_question, side,
                    entry_price, entry_price, quantity, stop_loss, take_profit,
                    trailing_stop_pct, entry_price
                ))
                
                position_id = cursor.lastrowid
                logger.info(f"Position created: {position_id} ({strategy_name} - {market_question})")
                return position_id
                
        except Exception as e:
            logger.error(f"Failed to create position: {e}")
            return 0
    
    def update_position_price(self, position_id: int, current_price: float):
        """
        Update position with current market price and recalculate P&L
        """
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                
                # Get position
                cursor.execute("SELECT * FROM positions WHERE id = ?", (position_id,))
                position = cursor.fetchone()
                
                if not position:
                    return
                
                position = dict(position)
                
                # Calculate P&L
                entry_price = position["entry_price"]
                quantity = position["quantity"]
                side = position["side"]
                
                if side == "YES":
                    pnl = (current_price - entry_price) * quantity
                    pnl_pct = ((current_price - entry_price) / entry_price) * 100
                else:  # NO
                    pnl = (entry_price - current_price) * quantity
                    pnl_pct = ((entry_price - current_price) / entry_price) * 100
                
                # Update highest price for trailing stop
                highest_price = position.get("highest_price", entry_price)
                if current_price > highest_price:
                    highest_price = current_price
                
                # Update database
                cursor.execute("""
                    UPDATE positions
                    SET current_price = ?,
                        unrealized_pnl = ?,
                        unrealized_pnl_pct = ?,
                        highest_price = ?
                    WHERE id = ?
                """, (current_price, pnl, pnl_pct, highest_price, position_id))
                
        except Exception as e:
            logger.error(f"Failed to update position price: {e}")
    
    def close_position(
        self,
        position_id: int,
        exit_price: float,
        exit_reason: str
    ) -> bool:
        """
        Close a position
        
        Args:
            position_id: Position ID
            exit_price: Exit price
            exit_reason: Reason for exit (TAKE_PROFIT, STOP_LOSS, MANUAL, etc.)
        
        Returns:
            True if successful
        """
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                
                # Get position
                cursor.execute("SELECT * FROM positions WHERE id = ?", (position_id,))
                position = cursor.fetchone()
                
                if not position:
                    logger.error(f"Position {position_id} not found")
                    return False
                
                position = dict(position)
                
                # Calculate realized P&L
                entry_price = position["entry_price"]
                quantity = position["quantity"]
                side = position["side"]
                
                if side == "YES":
                    realized_pnl = (exit_price - entry_price) * quantity
                else:  # NO
                    realized_pnl = (entry_price - exit_price) * quantity
                
                # Update position
                cursor.execute("""
                    UPDATE positions
                    SET status = 'CLOSED',
                        closed_at = ?,
                        exit_price = ?,
                        exit_reason = ?,
                        realized_pnl = ?
                    WHERE id = ?
                """, (datetime.now(), exit_price, exit_reason, realized_pnl, position_id))
                
                logger.info(f"Position closed: {position_id} ({exit_reason}) P&L: {realized_pnl:.2f}")
                
                # Remove from cache
                if position_id in self.positions_cache:
                    del self.positions_cache[position_id]
                
                return True
                
        except Exception as e:
            logger.error(f"Failed to close position: {e}")
            return False
    
    def get_open_positions(self) -> List[Dict]:
        """
        Get all open positions
        
        Returns:
            List of position dicts
        """
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT * FROM positions
                    WHERE status = 'OPEN'
                    ORDER BY opened_at DESC
                """)
                
                positions = [dict(row) for row in cursor.fetchall()]
                return positions
                
        except Exception as e:
            logger.error(f"Failed to get open positions: {e}")
            return []
    
    def get_position(self, position_id: int) -> Optional[Dict]:
        """Get a specific position"""
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT * FROM positions WHERE id = ?", (position_id,))
                row = cursor.fetchone()
                return dict(row) if row else None
        except Exception as e:
            logger.error(f"Failed to get position: {e}")
            return None
    
    def update_all_positions(self):
        """
        Update prices for all open positions
        Called periodically by bot engine
        """
        positions = self.get_open_positions()
        
        for position in positions:
            try:
                # Get current market price
                market_id = position["market_id"]
                current_price = executor.get_market_price(market_id)
                
                if current_price:
                    self.update_position_price(position["id"], current_price)
                    
            except Exception as e:
                logger.error(f"Failed to update position {position['id']}: {e}")
    
    def get_strategy_positions(self, strategy_name: str) -> List[Dict]:
        """Get all open positions for a specific strategy"""
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT * FROM positions
                    WHERE status = 'OPEN' AND strategy_name = ?
                    ORDER BY opened_at DESC
                """, (strategy_name,))
                
                return [dict(row) for row in cursor.fetchall()]
                
        except Exception as e:
            logger.error(f"Failed to get strategy positions: {e}")
            return []
    
    def get_position_count(self) -> int:
        """Get count of open positions"""
        try:
            with db._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT COUNT(*) as count FROM positions WHERE status = 'OPEN'")
                result = cursor.fetchone()
                return result["count"] if result else 0
        except Exception as e:
            logger.error(f"Failed to get position count: {e}")
            return 0


# Singleton instance
position_manager = PositionManager()
