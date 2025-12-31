"""
Default Settings for Trading Bot
All values set to 0 by default - user must configure manually

Supported Strategies:
- WHALE: Follow large traders (whale tracking)
- ARBITRAGE: Negative risk / guaranteed profit opportunities
- FADE: Contrarian betting against overhyped markets
- MONTE_CARLO: Quantitative edge based on simulations
- VOLUME_SPIKE: Unusual volume activity detection
- COMBINED: Multi-factor signal combination
"""

DEFAULT_BOT_SETTINGS = {
    "bot_enabled": False,
    "mode": "PAUSED",  # PAUSED, SEMI_AUTO, FULL_AUTO
    "total_capital": 0.0,
    "max_daily_loss_pct": 0.0,
    "max_positions": 0,
    "max_exposure_pct": 0.0,
    "scan_interval_seconds": 60,  # How often to scan for signals
    "min_confidence": "LOW"  # LOW, MEDIUM, HIGH - minimum signal confidence to trade
}

DEFAULT_STRATEGY_CONFIGS = {
    "WHALE": {
        "enabled": False,
        "capital_allocated": 0.0,
        "description": "Follow smart money - copy trades from successful large traders",
        "filters": {
            "min_volume": 10000.0,  # Minimum whale trade size in USD
            "min_score": 50.0,  # Minimum whale score (0-100)
            "min_liquidity": 5000.0,  # Minimum market liquidity
            "min_win_rate": 55.0  # Minimum whale win rate %
        },
        "position_sizing": {
            "type": "FIXED_AMOUNT",  # FIXED_AMOUNT, PERCENTAGE, KELLY
            "amount": 0.0,
            "percentage": 0.0,  # If type is PERCENTAGE
            "max_per_market": 0.0
        },
        "exit_rules": {
            "take_profit_pct": 0.0,
            "stop_loss_pct": 0.0,
            "trailing_stop_enabled": False,
            "trailing_stop_pct": 0.0,
            "max_hold_hours": 0  # 0 = no time limit
        },
        "limits": {
            "max_trades_per_day": 0,
            "cooldown_minutes": 0,  # Minutes between trades
            "max_concurrent_positions": 0
        }
    },

    "ARBITRAGE": {
        "enabled": False,
        "capital_allocated": 0.0,
        "description": "Risk-free profit from mispriced mutually exclusive markets",
        "filters": {
            "min_profit_pct": 2.0,  # Minimum arbitrage profit %
            "min_liquidity_per_market": 100.0,  # Min liquidity per market
            "max_markets_in_event": 10,  # Max markets to buy in one event
            "min_sum_yes": 1.02  # Sum(YES prices) threshold
        },
        "position_sizing": {
            "type": "KELLY",
            "kelly_fraction": 0.25,  # Conservative Kelly
            "max_per_opportunity": 0.0
        },
        "exit_rules": {
            "auto_close_on_resolve": True,
            "early_exit_profit_pct": 0.0  # Exit early if this profit % reached
        },
        "limits": {
            "max_trades_per_day": 0,
            "max_concurrent_sets": 0  # Max arbitrage sets open
        }
    },

    "FADE": {
        "enabled": False,
        "capital_allocated": 0.0,
        "description": "Bet against overhyped markets - contrarian strategy",
        "filters": {
            "min_price": 0.60,  # Min YES price to fade
            "max_price": 0.95,  # Max YES price (avoid resolved)
            "min_liquidity": 2000.0,
            "sentiment_threshold": 55,  # Greed index threshold
            "min_hype_score": 60.0  # Minimum hype score
        },
        "position_sizing": {
            "type": "FIXED_AMOUNT",
            "amount": 0.0,
            "percentage": 0.0,
            "max_per_market": 0.0
        },
        "exit_rules": {
            "mean_reversion_target": 0.50,  # Target price for mean reversion
            "stop_loss_pct": 0.0,
            "take_profit_pct": 0.0,
            "exit_on_sentiment_reversal": False,  # Exit if sentiment drops
            "max_hold_hours": 0
        },
        "limits": {
            "max_trades_per_day": 0,
            "cooldown_minutes": 0
        }
    },

    "MONTE_CARLO": {
        "enabled": False,
        "capital_allocated": 0.0,
        "description": "Quantitative edge from Monte Carlo probability simulations",
        "filters": {
            "min_edge_pct": 5.0,  # Minimum edge % to trade
            "min_liquidity": 5000.0,
            "min_simulations": 10000,  # Simulation count
            "assets": ["BTC", "ETH", "SOL", "SPX", "GOLD"]  # Supported assets
        },
        "position_sizing": {
            "type": "KELLY",
            "kelly_fraction": 0.25,
            "max_per_market": 0.0
        },
        "exit_rules": {
            "edge_threshold": 2.0,  # Exit if edge drops below this %
            "stop_loss_pct": 0.0,
            "take_profit_pct": 0.0,
            "time_decay_days": 0,  # Exit N days before event
            "recalculate_interval_hours": 24  # Re-run MC every N hours
        },
        "limits": {
            "max_trades_per_day": 0,
            "max_concurrent_positions": 0
        }
    },

    "VOLUME_SPIKE": {
        "enabled": False,
        "capital_allocated": 0.0,
        "description": "Detect and trade unusual volume spikes",
        "filters": {
            "min_spike_ratio": 2.0,  # Minimum volume spike (2x = 200%)
            "min_volume": 10000.0,  # Minimum absolute volume
            "min_liquidity": 5000.0,
            "avg_window_days": 7  # Days for average calculation
        },
        "position_sizing": {
            "type": "FIXED_AMOUNT",
            "amount": 0.0,
            "percentage": 0.0,
            "max_per_market": 0.0
        },
        "exit_rules": {
            "take_profit_pct": 0.0,
            "stop_loss_pct": 0.0,
            "trailing_stop_enabled": False,
            "trailing_stop_pct": 0.0,
            "max_hold_hours": 0,
            "exit_on_volume_drop": False  # Exit when volume normalizes
        },
        "limits": {
            "max_trades_per_day": 0,
            "cooldown_minutes": 0
        }
    },

    "COMBINED": {
        "enabled": False,
        "capital_allocated": 0.0,
        "description": "Multi-factor scoring combining whale, volume, price, and quality signals",
        "filters": {
            "min_combined_score": 60.0,  # Minimum combined score (0-100)
            "min_liquidity": 5000.0,
            "require_whale": False,  # Must have whale activity
            "require_volume_spike": False  # Must have volume spike
        },
        "weights": {
            "whale": 0.30,  # 30% weight
            "volume": 0.30,  # 30% weight
            "price_movement": 0.20,  # 20% weight
            "market_quality": 0.20  # 20% weight
        },
        "position_sizing": {
            "type": "FIXED_AMOUNT",
            "amount": 0.0,
            "percentage": 0.0,
            "max_per_market": 0.0
        },
        "exit_rules": {
            "take_profit_pct": 0.0,
            "stop_loss_pct": 0.0,
            "trailing_stop_enabled": False,
            "trailing_stop_pct": 0.0,
            "max_hold_hours": 0
        },
        "limits": {
            "max_trades_per_day": 0,
            "cooldown_minutes": 0
        }
    }
}

# List of all available strategies
ALL_STRATEGIES = list(DEFAULT_STRATEGY_CONFIGS.keys())

DEFAULT_RISK_SETTINGS = {
    "circuit_breaker": {
        "max_daily_loss_pct": 0.0,
        "max_consecutive_losses": 5,  # Stop after 5 consecutive losses
        "max_drawdown_pct": 0.0,
        "pause_on_api_errors": 3  # Pause after 3 API errors
    },
    "diversification": {
        "max_per_market_pct": 0.0,  # Max % of capital per market
        "max_per_event_pct": 0.0,  # Max % per event
        "max_per_strategy_pct": 0.0  # Max % per strategy
    }
}

# Strategy metadata for UI display
STRATEGY_METADATA = {
    "WHALE": {
        "emoji": "🐋",
        "name": "Whale Tracker",
        "color": "indigo",
        "risk_level": "Medium",
        "description_short": "Follow smart money"
    },
    "ARBITRAGE": {
        "emoji": "🧩",
        "name": "Arbitrage",
        "color": "green",
        "risk_level": "Low",
        "description_short": "Risk-free profit"
    },
    "FADE": {
        "emoji": "🐻",
        "name": "Fade / Contrarian",
        "color": "rose",
        "risk_level": "Medium-High",
        "description_short": "Bet against hype"
    },
    "MONTE_CARLO": {
        "emoji": "📊",
        "name": "Monte Carlo",
        "color": "fuchsia",
        "risk_level": "Medium",
        "description_short": "Quantitative edge"
    },
    "VOLUME_SPIKE": {
        "emoji": "📈",
        "name": "Volume Spike",
        "color": "amber",
        "risk_level": "Medium",
        "description_short": "Unusual activity"
    },
    "COMBINED": {
        "emoji": "🎯",
        "name": "Multi-Factor",
        "color": "sky",
        "risk_level": "Medium",
        "description_short": "Combined signals"
    }
}


# ============================================================================
# ADVANCED TRADING FEATURES
# ============================================================================

# Confluence Detection - Multi-strategy signal agreement
CONFLUENCE_SETTINGS = {
    "enabled": True,
    "min_strategies": 2,  # Minimum strategies required for confluence
    "min_direction_agreement": 0.60,  # 60% must agree on direction
    "include_isolated_signals": True,  # Include single-strategy signals
    "min_isolated_score": 60.0,  # Minimum score for isolated signals
    "boost_multipliers": {
        1: 1.0,   # Single strategy - no boost
        2: 1.3,   # 2 strategies agree - 30% boost
        3: 1.6,   # 3 strategies agree - 60% boost
        4: 2.0    # 4+ strategies agree - 100% boost
    },
    "strategy_weights": {
        "ARBITRAGE": 1.5,      # High confidence, low risk
        "MONTE_CARLO": 1.3,    # Quantitative edge
        "WHALE": 1.2,          # Smart money following
        "VOLUME_SPIKE": 1.0,   # Volume-based signal
        "COMBINED": 1.0,       # Multi-factor
        "FADE": 0.8            # Contrarian (less reliable)
    }
}

# Smart Position Sizing - Dynamic size based on multiple factors
SMART_SIZING_SETTINGS = {
    "enabled": True,
    "min_liquidity": 5000.0,  # Minimum market liquidity
    "min_position": 5.0,      # Minimum position size ($)
    "max_position": 500.0,    # Maximum position size ($)
    "max_portfolio_pct": 0.10,  # Max 10% of portfolio per position
    "confidence_multipliers": {
        "HIGH": 1.3,
        "MEDIUM": 1.0,
        "LOW": 0.7
    },
    "confluence_multipliers": {
        1: 1.0,
        2: 1.15,
        3: 1.25,
        4: 1.35
    },
    "liquidity_thresholds": [
        # (min_liquidity, multiplier)
        (100000, 1.0),
        (50000, 0.9),
        (20000, 0.8),
        (10000, 0.7),
        (0, 0.6)
    ]
}

# Market Regime Detection - Adjust strategies based on market conditions
MARKET_REGIME_SETTINGS = {
    "enabled": True,
    "update_interval_minutes": 30,  # How often to recalculate regime
    "volatility_high": 15.0,    # High volatility threshold
    "volatility_low": 5.0,      # Low volatility threshold
    "volume_high": 2.0,         # High volume ratio (2x normal)
    "volume_low": 0.8,          # Low volume ratio
    "bias_threshold": 0.65,     # Strong directional bias threshold
    "regime_strategy_weights": {
        "TRENDING": {
            "WHALE": 1.3,
            "VOLUME_SPIKE": 1.2,
            "MONTE_CARLO": 1.0,
            "COMBINED": 1.0,
            "ARBITRAGE": 0.8,
            "FADE": 0.5
        },
        "RANGING": {
            "FADE": 1.3,
            "ARBITRAGE": 1.2,
            "MONTE_CARLO": 1.1,
            "COMBINED": 1.0,
            "WHALE": 0.8,
            "VOLUME_SPIKE": 0.7
        },
        "VOLATILE": {
            "MONTE_CARLO": 1.2,
            "ARBITRAGE": 1.1,
            "COMBINED": 0.8,
            "WHALE": 0.6,
            "VOLUME_SPIKE": 0.5,
            "FADE": 0.4
        },
        "CALM": {
            "ARBITRAGE": 1.5,
            "MONTE_CARLO": 1.1,
            "COMBINED": 0.9,
            "WHALE": 0.8,
            "FADE": 0.7,
            "VOLUME_SPIKE": 0.6
        }
    },
    "regime_size_multipliers": {
        "TRENDING": 1.1,
        "RANGING": 1.0,
        "VOLATILE": 0.7,
        "CALM": 1.2
    }
}

# Entry Optimizer - Validate entry conditions
ENTRY_OPTIMIZER_SETTINGS = {
    "enabled": True,
    "max_spread_pct": 2.0,      # Maximum bid-ask spread
    "min_liquidity": 5000.0,    # Minimum market liquidity
    "max_momentum_pct": 10.0,   # Maximum recent price change
    "cooldown_hours": 1.0,      # Hours between trades on same market
    "min_score_to_enter": 60.0,  # Minimum optimization score
    # Hour weights (UTC) - higher = better trading hour
    "hour_weights": {
        0: 0.6, 1: 0.5, 2: 0.5, 3: 0.5, 4: 0.6, 5: 0.7,
        6: 0.8, 7: 0.9, 8: 1.0, 9: 1.0, 10: 1.0, 11: 1.0,
        12: 1.0, 13: 1.0, 14: 1.0, 15: 1.0, 16: 1.0, 17: 0.9,
        18: 0.8, 19: 0.7, 20: 0.7, 21: 0.7, 22: 0.6, 23: 0.6
    }
}

# Dynamic Exit Management - Advanced exit strategies
DYNAMIC_EXIT_SETTINGS = {
    "enabled": True,
    # Partial take profit
    "partial_tp_enabled": True,
    "partial_tp_threshold_pct": 15.0,  # Take partial at +15%
    "partial_tp_exit_pct": 0.5,        # Exit 50% of position
    # Breakeven stop
    "breakeven_stop_enabled": True,
    "breakeven_threshold_pct": 10.0,   # Move to breakeven at +10%
    # Signal reversal
    "signal_reversal_enabled": True,
    "min_reversal_signals": 2,         # Need 2+ opposite signals
    "reversal_min_score": 60.0         # Minimum score for reversal signals
}

# Strategy Performance Tracking
PERFORMANCE_TRACKING_SETTINGS = {
    "enabled": True,
    "lookback_days": 30,               # Days to consider for stats
    "min_trades_for_weight": 5,        # Minimum trades before adjusting weights
    "update_weights_interval_hours": 24,  # How often to update adaptive weights
    "weight_range": {
        "min": 0.5,
        "max": 1.5,
        "default": 1.0
    },
    "win_rate_thresholds": {
        "excellent": 70,  # weight 1.3
        "good": 60,       # weight 1.1
        "average": 50,    # weight 1.0
        "poor": 40,       # weight 0.7
        "bad": 0          # weight 0.5
    }
}
