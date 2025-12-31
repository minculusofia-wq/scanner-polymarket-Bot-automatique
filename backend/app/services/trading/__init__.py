"""
Trading Bot Services Module

Core Components:
- BotEngine: Main orchestrator for automated trading
- SignalScanner: Unified scanner for all strategies
- Executor: Order execution via Polymarket CLOB API
- PositionManager: Position tracking and P&L calculation
- ExitManager: Automatic exit handling (TP/SL/Trailing/Dynamic)
- RiskManager: Risk validation and position sizing

Advanced Features:
- ConfluenceDetector: Multi-strategy signal agreement detection
- SmartSizer: Intelligent position sizing based on multiple factors
- MarketRegimeDetector: Market condition classification
- EntryOptimizer: Entry timing validation
- StrategyPerformanceTracker: Historical performance tracking
"""
from .bot_engine import TradingBotEngine, bot_engine, BotState, BotMode
from .signal_scanner import SignalScanner, signal_scanner, TradingSignal
from .executor import PolymarketExecutor, executor
from .position_manager import PositionManager, position_manager
from .exit_manager import ExitManager, exit_manager, ExitDecision
from .risk_manager import RiskManager, risk_manager

# Advanced trading modules
from .confluence_detector import ConfluenceDetector, confluence_detector, ConfluenceSignal
from .smart_sizer import SmartPositionSizer, smart_sizer, SizingResult
from .market_regime import MarketRegimeDetector, regime_detector, MarketRegime
from .entry_optimizer import EntryOptimizer, entry_optimizer, EntryOptimizationResult
from .strategy_performance import StrategyPerformanceTracker, strategy_tracker, StrategyStats

__all__ = [
    # Core Classes
    "TradingBotEngine",
    "SignalScanner",
    "PolymarketExecutor",
    "PositionManager",
    "ExitManager",
    "RiskManager",
    # Advanced Classes
    "ConfluenceDetector",
    "SmartPositionSizer",
    "MarketRegimeDetector",
    "EntryOptimizer",
    "StrategyPerformanceTracker",
    # Core Singleton instances
    "bot_engine",
    "signal_scanner",
    "executor",
    "position_manager",
    "exit_manager",
    "risk_manager",
    # Advanced Singleton instances
    "confluence_detector",
    "smart_sizer",
    "regime_detector",
    "entry_optimizer",
    "strategy_tracker",
    # Enums/Types
    "BotState",
    "BotMode",
    "TradingSignal",
    "ConfluenceSignal",
    "SizingResult",
    "MarketRegime",
    "EntryOptimizationResult",
    "StrategyStats",
    "ExitDecision",
]
