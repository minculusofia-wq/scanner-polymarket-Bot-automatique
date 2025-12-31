"""
Trading Bot API Endpoints

Endpoints:
- Bot Control: /start, /stop, /pause, /resume
- Settings: /settings (GET/PUT)
- Credentials: /credentials (GET/POST)
- Positions: /positions, /positions/{id}/close
- Signals: /scan, /signals, /signals/{market_id}/approve, /signals/{market_id}/reject
- Trades: /trades
- Performance: /performance
- Emergency: /emergency/close-all
"""
import json
import os
from typing import Dict, List, Optional
from datetime import datetime, timedelta
from pathlib import Path
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.core.database import db
from app.core.defaults import DEFAULT_BOT_SETTINGS, DEFAULT_STRATEGY_CONFIGS, ALL_STRATEGIES, STRATEGY_METADATA
from app.core.logger import get_logger
from app.services.trading.bot_engine import bot_engine
from app.services.trading.position_manager import position_manager
from app.services.trading.executor import executor

logger = get_logger(__name__)
router = APIRouter()


# ===== Pydantic Models =====

class BotSettingsUpdate(BaseModel):
    bot_enabled: Optional[bool] = None
    mode: Optional[str] = None
    total_capital: Optional[float] = None
    max_daily_loss_pct: Optional[float] = None
    max_positions: Optional[int] = None
    max_exposure_pct: Optional[float] = None


class StrategyConfigUpdate(BaseModel):
    enabled: Optional[bool] = None
    capital_allocated: Optional[float] = None
    filters: Optional[Dict] = None
    position_sizing: Optional[Dict] = None
    exit_rules: Optional[Dict] = None
    limits: Optional[Dict] = None


class CredentialsUpdate(BaseModel):
    private_key: Optional[str] = None
    api_key: Optional[str] = None
    api_secret: Optional[str] = None
    passphrase: Optional[str] = None
    chain_id: Optional[int] = 137  # Polygon mainnet


# ===== Credentials Endpoints =====

@router.get("/credentials")
async def get_credentials_status():
    """
    Get credentials status (not the actual keys for security).
    Returns whether credentials are configured and valid.
    """
    try:
        private_key = os.getenv("POLYMARKET_PRIVATE_KEY", "")
        api_key = os.getenv("POLYMARKET_API_KEY", "")
        api_secret = os.getenv("POLYMARKET_API_SECRET", "")
        passphrase = os.getenv("POLYMARKET_PASSPHRASE", "")
        chain_id = os.getenv("POLYMARKET_CHAIN_ID", "137")

        # Check if credentials are set
        has_private_key = bool(private_key and len(private_key) > 10)
        has_api_key = bool(api_key and len(api_key) > 5)
        has_api_secret = bool(api_secret and len(api_secret) > 5)
        has_passphrase = bool(passphrase and len(passphrase) > 3)

        # Mask the private key for display (show first 6 and last 4 chars)
        masked_key = ""
        if has_private_key:
            if private_key.startswith("0x"):
                masked_key = f"{private_key[:8]}...{private_key[-4:]}"
            else:
                masked_key = f"{private_key[:6]}...{private_key[-4:]}"

        # Mask the API key for display
        masked_api_key = ""
        if has_api_key:
            masked_api_key = f"{api_key[:8]}...{api_key[-4:]}"

        # Get wallet address if executor is ready
        wallet_address = ""
        if executor.is_ready():
            try:
                wallet_address = executor.get_wallet_address()
            except:
                pass

        return {
            "configured": has_private_key and has_api_key and has_api_secret and has_passphrase,
            "has_private_key": has_private_key,
            "has_api_credentials": has_api_key and has_api_secret and has_passphrase,
            "connected": executor.is_ready(),
            "masked_key": masked_key,
            "masked_api_key": masked_api_key,
            "wallet_address": wallet_address,
            "chain_id": int(chain_id),
            "chain_name": "Polygon" if chain_id == "137" else f"Chain {chain_id}"
        }
    except Exception as e:
        logger.error(f"Failed to get credentials status: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/credentials")
async def save_credentials(credentials: CredentialsUpdate):
    """
    Save Polymarket credentials to .env file.
    WARNING: This updates the .env file on disk.
    """
    try:
        env_path = Path(__file__).parent.parent.parent / ".env"

        if not env_path.exists():
            raise HTTPException(status_code=404, detail=".env file not found")

        # Read current .env content
        with open(env_path, "r") as f:
            lines = f.readlines()

        # Track which credentials have been updated
        updated = {
            "private_key": False,
            "api_key": False,
            "api_secret": False,
            "passphrase": False,
            "chain_id": False
        }

        # Update or keep existing credentials
        new_lines = []
        for line in lines:
            if line.startswith("POLYMARKET_PRIVATE_KEY="):
                if credentials.private_key:
                    new_lines.append(f"POLYMARKET_PRIVATE_KEY={credentials.private_key}\n")
                    updated["private_key"] = True
                else:
                    new_lines.append(line)
            elif line.startswith("POLYMARKET_API_KEY="):
                if credentials.api_key:
                    new_lines.append(f"POLYMARKET_API_KEY={credentials.api_key}\n")
                    updated["api_key"] = True
                else:
                    new_lines.append(line)
            elif line.startswith("POLYMARKET_API_SECRET="):
                if credentials.api_secret:
                    new_lines.append(f"POLYMARKET_API_SECRET={credentials.api_secret}\n")
                    updated["api_secret"] = True
                else:
                    new_lines.append(line)
            elif line.startswith("POLYMARKET_PASSPHRASE="):
                if credentials.passphrase:
                    new_lines.append(f"POLYMARKET_PASSPHRASE={credentials.passphrase}\n")
                    updated["passphrase"] = True
                else:
                    new_lines.append(line)
            elif line.startswith("POLYMARKET_CHAIN_ID="):
                new_lines.append(f"POLYMARKET_CHAIN_ID={credentials.chain_id}\n")
                updated["chain_id"] = True
            else:
                new_lines.append(line)

        # Add new credentials that weren't in the file
        if credentials.private_key and not updated["private_key"]:
            new_lines.append(f"POLYMARKET_PRIVATE_KEY={credentials.private_key}\n")
        if credentials.api_key and not updated["api_key"]:
            new_lines.append(f"POLYMARKET_API_KEY={credentials.api_key}\n")
        if credentials.api_secret and not updated["api_secret"]:
            new_lines.append(f"POLYMARKET_API_SECRET={credentials.api_secret}\n")
        if credentials.passphrase and not updated["passphrase"]:
            new_lines.append(f"POLYMARKET_PASSPHRASE={credentials.passphrase}\n")
        if not updated["chain_id"]:
            new_lines.append(f"POLYMARKET_CHAIN_ID={credentials.chain_id}\n")

        # Write back
        with open(env_path, "w") as f:
            f.writelines(new_lines)

        # Update environment variables in current process
        if credentials.private_key:
            os.environ["POLYMARKET_PRIVATE_KEY"] = credentials.private_key
        if credentials.api_key:
            os.environ["POLYMARKET_API_KEY"] = credentials.api_key
        if credentials.api_secret:
            os.environ["POLYMARKET_API_SECRET"] = credentials.api_secret
        if credentials.passphrase:
            os.environ["POLYMARKET_PASSPHRASE"] = credentials.passphrase
        os.environ["POLYMARKET_CHAIN_ID"] = str(credentials.chain_id)

        # Reinitialize executor with new credentials
        executor.reinitialize()

        return {
            "status": "success",
            "message": "Credentials saved successfully",
            "connected": executor.is_ready()
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to save credentials: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/credentials/test")
async def test_credentials():
    """
    Test the current credentials by attempting to connect and get balance.
    """
    try:
        if not executor.is_ready():
            return {
                "success": False,
                "error": "Executor not ready. Check if private key is configured.",
                "balance": None
            }

        # Try to get balance
        balance = executor.get_balance()
        wallet_address = executor.get_wallet_address()

        return {
            "success": True,
            "wallet_address": wallet_address,
            "balance": balance,
            "chain_id": int(os.getenv("POLYMARKET_CHAIN_ID", "137"))
        }

    except Exception as e:
        logger.error(f"Failed to test credentials: {e}")
        return {
            "success": False,
            "error": str(e),
            "balance": None
        }


# ===== Bot Control Endpoints =====

@router.get("/status")
async def get_bot_status():
    """Get bot status"""
    try:
        status = bot_engine.get_status()
        
        # Add additional info
        balance = executor.get_balance() if executor.is_ready() else 0
        
        # Get daily P&L
        daily_pnl = _get_daily_pnl()
        
        return {
            **status,
            "balance": balance,
            "daily_pnl": daily_pnl
        }
    except Exception as e:
        logger.error(f"Failed to get bot status: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/start")
async def start_bot():
    """Start the trading bot"""
    try:
        success = await bot_engine.start()
        
        if success:
            return {"status": "started", "message": "Bot started successfully"}
        else:
            raise HTTPException(status_code=400, detail="Failed to start bot")
            
    except Exception as e:
        logger.error(f"Failed to start bot: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/stop")
async def stop_bot():
    """Stop the trading bot"""
    try:
        await bot_engine.stop()
        return {"status": "stopped", "message": "Bot stopped successfully"}
    except Exception as e:
        logger.error(f"Failed to stop bot: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/pause")
async def pause_bot():
    """Pause the trading bot"""
    try:
        await bot_engine.pause()
        return {"status": "paused", "message": "Bot paused successfully"}
    except Exception as e:
        logger.error(f"Failed to pause bot: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/resume")
async def resume_bot():
    """Resume the trading bot"""
    try:
        await bot_engine.resume()
        return {"status": "running", "message": "Bot resumed successfully"}
    except Exception as e:
        logger.error(f"Failed to resume bot: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ===== Settings Endpoints =====

@router.get("/settings")
async def get_settings():
    """Get all bot settings"""
    try:
        with db._get_connection() as conn:
            cursor = conn.cursor()
            
            # Get bot settings
            cursor.execute("SELECT * FROM bot_settings WHERE id = 1")
            bot_row = cursor.fetchone()
            
            if bot_row:
                bot_settings = dict(bot_row)
            else:
                # Create default settings
                _initialize_default_settings()
                bot_settings = DEFAULT_BOT_SETTINGS
            
            # Get strategy configs
            cursor.execute("SELECT * FROM strategy_configs")
            strategy_rows = cursor.fetchall()
            
            strategies = {}
            for row in strategy_rows:
                strategy_dict = dict(row)
                strategy_name = strategy_dict["strategy_name"]
                
                # Parse JSON fields
                for field in ["filters", "position_sizing", "exit_rules", "limits"]:
                    if strategy_dict.get(field):
                        try:
                            strategy_dict[field] = json.loads(strategy_dict[field])
                        except:
                            pass
                
                strategies[strategy_name] = strategy_dict
            
            return {
                "bot": bot_settings,
                "strategies": strategies
            }
            
    except Exception as e:
        logger.error(f"Failed to get settings: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/settings")
async def update_settings(settings: Dict):
    """Update bot settings"""
    try:
        with db._get_connection() as conn:
            cursor = conn.cursor()
            
            # Update bot settings
            if "bot" in settings:
                bot_settings = settings["bot"]
                
                # Check if settings exist
                cursor.execute("SELECT id FROM bot_settings WHERE id = 1")
                exists = cursor.fetchone()
                
                if exists:
                    # Update
                    cursor.execute("""
                        UPDATE bot_settings
                        SET bot_enabled = ?, mode = ?, total_capital = ?,
                            max_daily_loss_pct = ?, max_positions = ?, max_exposure_pct = ?,
                            updated_at = ?
                        WHERE id = 1
                    """, (
                        bot_settings.get("bot_enabled", False),
                        bot_settings.get("mode", "PAUSED"),
                        bot_settings.get("total_capital", 0.0),
                        bot_settings.get("max_daily_loss_pct", 0.0),
                        bot_settings.get("max_positions", 0),
                        bot_settings.get("max_exposure_pct", 0.0),
                        datetime.now()
                    ))
                else:
                    # Insert
                    cursor.execute("""
                        INSERT INTO bot_settings
                        (id, bot_enabled, mode, total_capital, max_daily_loss_pct, max_positions, max_exposure_pct)
                        VALUES (1, ?, ?, ?, ?, ?, ?)
                    """, (
                        bot_settings.get("bot_enabled", False),
                        bot_settings.get("mode", "PAUSED"),
                        bot_settings.get("total_capital", 0.0),
                        bot_settings.get("max_daily_loss_pct", 0.0),
                        bot_settings.get("max_positions", 0),
                        bot_settings.get("max_exposure_pct", 0.0)
                    ))
            
            # Update strategy configs
            if "strategies" in settings:
                for strategy_name, strategy_config in settings["strategies"].items():
                    # Check if exists
                    cursor.execute("SELECT id FROM strategy_configs WHERE strategy_name = ?", (strategy_name,))
                    exists = cursor.fetchone()
                    
                    # Convert dicts to JSON
                    filters_json = json.dumps(strategy_config.get("filters", {}))
                    position_sizing_json = json.dumps(strategy_config.get("position_sizing", {}))
                    exit_rules_json = json.dumps(strategy_config.get("exit_rules", {}))
                    limits_json = json.dumps(strategy_config.get("limits", {}))
                    
                    if exists:
                        # Update
                        cursor.execute("""
                            UPDATE strategy_configs
                            SET enabled = ?, capital_allocated = ?, filters = ?,
                                position_sizing = ?, exit_rules = ?, limits = ?, updated_at = ?
                            WHERE strategy_name = ?
                        """, (
                            strategy_config.get("enabled", False),
                            strategy_config.get("capital_allocated", 0.0),
                            filters_json,
                            position_sizing_json,
                            exit_rules_json,
                            limits_json,
                            datetime.now(),
                            strategy_name
                        ))
                    else:
                        # Insert
                        cursor.execute("""
                            INSERT INTO strategy_configs
                            (strategy_name, enabled, capital_allocated, filters, position_sizing, exit_rules, limits)
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                        """, (
                            strategy_name,
                            strategy_config.get("enabled", False),
                            strategy_config.get("capital_allocated", 0.0),
                            filters_json,
                            position_sizing_json,
                            exit_rules_json,
                            limits_json
                        ))
        
        # Create backup
        _create_settings_backup(settings)
        
        return {"status": "success", "message": "Settings updated successfully"}
        
    except Exception as e:
        logger.error(f"Failed to update settings: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ===== Position Endpoints =====

@router.get("/positions")
async def get_positions(status: Optional[str] = "OPEN"):
    """Get positions"""
    try:
        positions = position_manager.get_open_positions() if status == "OPEN" else _get_all_positions()
        return {"positions": positions, "total": len(positions)}
    except Exception as e:
        logger.error(f"Failed to get positions: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/positions/{position_id}")
async def get_position(position_id: int):
    """Get a specific position"""
    try:
        position = position_manager.get_position(position_id)
        if not position:
            raise HTTPException(status_code=404, detail="Position not found")
        return position
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get position: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/positions/{position_id}/close")
async def close_position(position_id: int):
    """Close a specific position"""
    try:
        from app.services.trading.exit_manager import exit_manager
        
        success = exit_manager.execute_exit(
            position_id=position_id,
            exit_reason="MANUAL",
            force_market_order=True
        )
        
        if success:
            return {"status": "success", "message": f"Position {position_id} closed"}
        else:
            raise HTTPException(status_code=400, detail="Failed to close position")
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to close position: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/emergency/close-all")
async def close_all_positions():
    """Emergency: Close all open positions"""
    try:
        from app.services.trading.exit_manager import exit_manager
        
        positions = position_manager.get_open_positions()
        closed_count = 0
        
        for position in positions:
            success = exit_manager.execute_exit(
                position_id=position["id"],
                exit_reason="EMERGENCY_MANUAL",
                force_market_order=True
            )
            if success:
                closed_count += 1
        
        # Stop bot
        await bot_engine.stop()
        
        return {
            "status": "success",
            "message": f"Closed {closed_count}/{len(positions)} positions",
            "closed": closed_count,
            "total": len(positions)
        }
        
    except Exception as e:
        logger.error(f"Failed to close all positions: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ===== Trade History Endpoints =====

@router.get("/trades")
async def get_trades(
    strategy: Optional[str] = None,
    limit: int = 50,
    offset: int = 0
):
    """Get trade history"""
    try:
        with db._get_connection() as conn:
            cursor = conn.cursor()
            
            if strategy:
                cursor.execute("""
                    SELECT * FROM trades
                    WHERE strategy_name = ?
                    ORDER BY timestamp DESC
                    LIMIT ? OFFSET ?
                """, (strategy, limit, offset))
            else:
                cursor.execute("""
                    SELECT * FROM trades
                    ORDER BY timestamp DESC
                    LIMIT ? OFFSET ?
                """, (limit, offset))
            
            trades = [dict(row) for row in cursor.fetchall()]
            
            return {"trades": trades, "total": len(trades)}
            
    except Exception as e:
        logger.error(f"Failed to get trades: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ===== Performance Endpoints =====

@router.get("/performance")
async def get_performance(days: int = 7):
    """Get performance metrics"""
    try:
        with db._get_connection() as conn:
            cursor = conn.cursor()

            since = datetime.now() - timedelta(days=days)

            cursor.execute("""
                SELECT * FROM performance
                WHERE date >= ?
                ORDER BY date DESC
            """, (since,))

            performance = [dict(row) for row in cursor.fetchall()]

            return {"performance": performance, "days": days}

    except Exception as e:
        logger.error(f"Failed to get performance: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ===== Signal Scanning Endpoints =====

@router.post("/scan")
async def trigger_scan():
    """
    Trigger an immediate scan of all enabled strategies.
    Returns the signals found.
    """
    try:
        signals = await bot_engine.scan_now()
        return {
            "status": "success",
            "signals": signals,
            "count": len(signals),
            "timestamp": datetime.utcnow().isoformat()
        }
    except Exception as e:
        logger.error(f"Failed to trigger scan: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/signals")
async def get_pending_signals():
    """
    Get pending signals awaiting manual approval (SEMI_AUTO mode).
    """
    try:
        signals = bot_engine.get_pending_signals()
        return {
            "signals": signals,
            "count": len(signals),
            "mode": bot_engine.mode.value
        }
    except Exception as e:
        logger.error(f"Failed to get pending signals: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/signals/{market_id}/approve")
async def approve_signal(market_id: str):
    """
    Approve a pending signal for execution (SEMI_AUTO mode).
    """
    try:
        success = await bot_engine.approve_signal(market_id)

        if success:
            return {"status": "success", "message": f"Signal {market_id} approved and executed"}
        else:
            raise HTTPException(status_code=404, detail="Signal not found or execution failed")

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to approve signal: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/signals/{market_id}/reject")
async def reject_signal(market_id: str):
    """
    Reject a pending signal (SEMI_AUTO mode).
    """
    try:
        success = await bot_engine.reject_signal(market_id)

        if success:
            return {"status": "success", "message": f"Signal {market_id} rejected"}
        else:
            raise HTTPException(status_code=404, detail="Signal not found")

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to reject signal: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/signals")
async def clear_pending_signals():
    """
    Clear all pending signals.
    """
    try:
        bot_engine.clear_pending_signals()
        return {"status": "success", "message": "All pending signals cleared"}
    except Exception as e:
        logger.error(f"Failed to clear signals: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ===== Strategy Metadata Endpoints =====

@router.get("/strategies")
async def get_available_strategies():
    """
    Get list of all available strategies with metadata.
    """
    try:
        strategies = []
        for name in ALL_STRATEGIES:
            meta = STRATEGY_METADATA.get(name, {})
            default_config = DEFAULT_STRATEGY_CONFIGS.get(name, {})

            strategies.append({
                "name": name,
                "display_name": meta.get("name", name),
                "emoji": meta.get("emoji", "📊"),
                "color": meta.get("color", "gray"),
                "risk_level": meta.get("risk_level", "Medium"),
                "description_short": meta.get("description_short", ""),
                "description": default_config.get("description", ""),
                "default_config": default_config
            })

        return {"strategies": strategies, "count": len(strategies)}

    except Exception as e:
        logger.error(f"Failed to get strategies: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/strategies/{strategy_name}")
async def get_strategy_details(strategy_name: str):
    """
    Get detailed info for a specific strategy.
    """
    try:
        strategy_name = strategy_name.upper()

        if strategy_name not in ALL_STRATEGIES:
            raise HTTPException(status_code=404, detail=f"Strategy {strategy_name} not found")

        meta = STRATEGY_METADATA.get(strategy_name, {})
        default_config = DEFAULT_STRATEGY_CONFIGS.get(strategy_name, {})

        # Get current config from database
        current_config = {}
        with db._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM strategy_configs WHERE strategy_name = ?", (strategy_name,))
            row = cursor.fetchone()
            if row:
                current_config = dict(row)
                for field in ["filters", "position_sizing", "exit_rules", "limits"]:
                    if current_config.get(field):
                        try:
                            current_config[field] = json.loads(current_config[field])
                        except:
                            pass

        # Get strategy stats
        stats = _get_strategy_stats(strategy_name)

        return {
            "name": strategy_name,
            "display_name": meta.get("name", strategy_name),
            "emoji": meta.get("emoji", "📊"),
            "color": meta.get("color", "gray"),
            "risk_level": meta.get("risk_level", "Medium"),
            "description_short": meta.get("description_short", ""),
            "description": default_config.get("description", ""),
            "default_config": default_config,
            "current_config": current_config,
            "stats": stats
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get strategy details: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def _get_strategy_stats(strategy_name: str) -> Dict:
    """Get statistics for a strategy."""
    try:
        with db._get_connection() as conn:
            cursor = conn.cursor()

            # Total trades
            cursor.execute("""
                SELECT COUNT(*) as total_trades,
                       SUM(CASE WHEN status = 'FILLED' THEN 1 ELSE 0 END) as filled_trades
                FROM trades
                WHERE strategy_name = ?
            """, (strategy_name,))
            trades_row = cursor.fetchone()

            # P&L from positions
            cursor.execute("""
                SELECT COUNT(*) as total_positions,
                       SUM(CASE WHEN status = 'CLOSED' THEN 1 ELSE 0 END) as closed_positions,
                       SUM(CASE WHEN status = 'OPEN' THEN 1 ELSE 0 END) as open_positions,
                       SUM(CASE WHEN realized_pnl > 0 THEN 1 ELSE 0 END) as winning_positions,
                       SUM(realized_pnl) as total_pnl,
                       AVG(realized_pnl) as avg_pnl
                FROM positions
                WHERE strategy_name = ?
            """, (strategy_name,))
            positions_row = cursor.fetchone()

            total_trades = trades_row["total_trades"] if trades_row else 0
            filled_trades = trades_row["filled_trades"] if trades_row else 0
            total_positions = positions_row["total_positions"] if positions_row else 0
            closed_positions = positions_row["closed_positions"] if positions_row else 0
            open_positions = positions_row["open_positions"] if positions_row else 0
            winning_positions = positions_row["winning_positions"] if positions_row else 0
            total_pnl = positions_row["total_pnl"] if positions_row and positions_row["total_pnl"] else 0
            avg_pnl = positions_row["avg_pnl"] if positions_row and positions_row["avg_pnl"] else 0

            win_rate = (winning_positions / closed_positions * 100) if closed_positions > 0 else 0

            return {
                "total_trades": total_trades,
                "filled_trades": filled_trades,
                "total_positions": total_positions,
                "closed_positions": closed_positions,
                "open_positions": open_positions,
                "winning_positions": winning_positions,
                "win_rate": round(win_rate, 2),
                "total_pnl": round(total_pnl, 2),
                "avg_pnl": round(avg_pnl, 2)
            }

    except Exception as e:
        logger.error(f"Failed to get strategy stats: {e}")
        return {}


# ===== Helper Functions =====

def _initialize_default_settings():
    """Initialize default settings in database"""
    try:
        with db._get_connection() as conn:
            cursor = conn.cursor()
            
            # Insert default bot settings
            cursor.execute("""
                INSERT OR IGNORE INTO bot_settings
                (id, bot_enabled, mode, total_capital, max_daily_loss_pct, max_positions, max_exposure_pct)
                VALUES (1, 0, 'PAUSED', 0.0, 0.0, 0, 0.0)
            """)
            
            # Insert default strategy configs
            for strategy_name, config in DEFAULT_STRATEGY_CONFIGS.items():
                cursor.execute("""
                    INSERT OR IGNORE INTO strategy_configs
                    (strategy_name, enabled, capital_allocated, filters, position_sizing, exit_rules, limits)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (
                    strategy_name,
                    config["enabled"],
                    config["capital_allocated"],
                    json.dumps(config["filters"]),
                    json.dumps(config["position_sizing"]),
                    json.dumps(config["exit_rules"]),
                    json.dumps(config["limits"])
                ))
                
    except Exception as e:
        logger.error(f"Failed to initialize default settings: {e}")


def _create_settings_backup(settings: Dict):
    """Create a backup of settings"""
    try:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"settings_{timestamp}.json"
        
        with db._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO settings_backups
                (filename, settings_snapshot)
                VALUES (?, ?)
            """, (filename, json.dumps(settings)))
            
    except Exception as e:
        logger.error(f"Failed to create settings backup: {e}")


def _get_daily_pnl() -> float:
    """Get today's P&L"""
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
            return result["daily_pnl"] if result and result["daily_pnl"] else 0.0
    except Exception as e:
        logger.error(f"Failed to get daily P&L: {e}")
        return 0.0


def _get_all_positions() -> List[Dict]:
    """Get all positions (open and closed)"""
    try:
        with db._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT * FROM positions
                ORDER BY opened_at DESC
                LIMIT 100
            """)
            return [dict(row) for row in cursor.fetchall()]
    except Exception as e:
        logger.error(f"Failed to get all positions: {e}")
        return []
