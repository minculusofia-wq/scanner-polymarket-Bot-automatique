"""
Trading Bot Database Models
"""
from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime, Text, ForeignKey, JSON
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship
from datetime import datetime

Base = declarative_base()


class BotSettings(Base):
    """Global bot settings"""
    __tablename__ = "bot_settings"
    
    id = Column(Integer, primary_key=True)
    bot_enabled = Column(Boolean, default=False)
    mode = Column(String(20), default="PAUSED")  # PAUSED, SEMI_AUTO, FULL_AUTO
    total_capital = Column(Float, default=0.0)
    max_daily_loss_pct = Column(Float, default=0.0)
    max_positions = Column(Integer, default=0)
    max_exposure_pct = Column(Float, default=0.0)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class StrategyConfig(Base):
    """Configuration per strategy"""
    __tablename__ = "strategy_configs"
    
    id = Column(Integer, primary_key=True)
    strategy_name = Column(String(50), unique=True, nullable=False)  # WHALE, ARBITRAGE, FADE, MONTE_CARLO
    enabled = Column(Boolean, default=False)
    capital_allocated = Column(Float, default=0.0)
    filters = Column(JSON)  # Strategy-specific filters
    position_sizing = Column(JSON)  # Position sizing config
    exit_rules = Column(JSON)  # Exit strategy config
    limits = Column(JSON)  # Trading limits
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Trade(Base):
    """Trade history"""
    __tablename__ = "trades"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    strategy_name = Column(String(50), nullable=False)
    market_id = Column(String(100), nullable=False)
    market_question = Column(Text)
    side = Column(String(10), nullable=False)  # YES, NO
    entry_price = Column(Float, nullable=False)
    quantity = Column(Float, nullable=False)
    total_cost = Column(Float, nullable=False)
    fees = Column(Float, default=0.0)
    timestamp = Column(DateTime, default=datetime.utcnow)
    status = Column(String(20), default="PENDING")  # PENDING, FILLED, CANCELLED, FAILED
    tx_hash = Column(String(100))
    order_id = Column(String(100))
    error_message = Column(Text)
    
    # Relationship to positions
    positions = relationship("Position", back_populates="trade")


class Position(Base):
    """Open/closed positions"""
    __tablename__ = "positions"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_id = Column(Integer, ForeignKey("trades.id"), nullable=False)
    strategy_name = Column(String(50), nullable=False)
    market_id = Column(String(100), nullable=False)
    market_question = Column(Text)
    side = Column(String(10), nullable=False)  # YES, NO
    entry_price = Column(Float, nullable=False)
    current_price = Column(Float)
    quantity = Column(Float, nullable=False)
    unrealized_pnl = Column(Float, default=0.0)
    unrealized_pnl_pct = Column(Float, default=0.0)
    stop_loss = Column(Float)
    take_profit = Column(Float)
    trailing_stop_pct = Column(Float)
    highest_price = Column(Float)  # For trailing stop
    status = Column(String(20), default="OPEN")  # OPEN, CLOSED
    opened_at = Column(DateTime, default=datetime.utcnow)
    closed_at = Column(DateTime)
    exit_price = Column(Float)
    exit_reason = Column(String(50))  # TAKE_PROFIT, STOP_LOSS, MANUAL, etc.
    realized_pnl = Column(Float)
    
    # Relationships
    trade = relationship("Trade", back_populates="positions")
    arbitrage_sets = relationship("ArbitragePosition", back_populates="position")


class ArbitrageSet(Base):
    """Arbitrage position sets (multiple positions grouped)"""
    __tablename__ = "arbitrage_sets"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(String(100), nullable=False)
    event_title = Column(Text)
    strategy_name = Column(String(50), default="ARBITRAGE")
    total_cost = Column(Float)
    expected_payout = Column(Float)
    expected_profit_pct = Column(Float)
    current_value = Column(Float)
    unrealized_pnl = Column(Float)
    status = Column(String(20), default="OPEN")  # OPEN, CLOSED
    opened_at = Column(DateTime, default=datetime.utcnow)
    closed_at = Column(DateTime)
    realized_pnl = Column(Float)
    
    # Relationship to positions
    positions = relationship("ArbitragePosition", back_populates="arbitrage_set")


class ArbitragePosition(Base):
    """Link table between arbitrage sets and positions"""
    __tablename__ = "arbitrage_positions"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    set_id = Column(Integer, ForeignKey("arbitrage_sets.id"), nullable=False)
    position_id = Column(Integer, ForeignKey("positions.id"), nullable=False)
    
    # Relationships
    arbitrage_set = relationship("ArbitrageSet", back_populates="positions")
    position = relationship("Position", back_populates="arbitrage_sets")


class Performance(Base):
    """Daily performance metrics"""
    __tablename__ = "performance"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    date = Column(DateTime, nullable=False)
    strategy_name = Column(String(50))
    total_trades = Column(Integer, default=0)
    winning_trades = Column(Integer, default=0)
    losing_trades = Column(Integer, default=0)
    total_pnl = Column(Float, default=0.0)
    win_rate = Column(Float, default=0.0)
    avg_win = Column(Float, default=0.0)
    avg_loss = Column(Float, default=0.0)
    profit_factor = Column(Float, default=0.0)
    sharpe_ratio = Column(Float)
    max_drawdown = Column(Float)
    capital_end_of_day = Column(Float)


class CircuitBreakerEvent(Base):
    """Circuit breaker trigger history"""
    __tablename__ = "circuit_breaker_events"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    trigger_reason = Column(String(100), nullable=False)  # DAILY_LOSS, CONSECUTIVE_LOSSES, etc.
    trigger_value = Column(Float)
    threshold_value = Column(Float)
    action_taken = Column(String(50))  # STOP_BOT, PAUSE_BOT, CLOSE_ALL
    timestamp = Column(DateTime, default=datetime.utcnow)


class SettingsBackup(Base):
    """Settings backup metadata"""
    __tablename__ = "settings_backups"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    filename = Column(String(200), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    settings_snapshot = Column(JSON)
