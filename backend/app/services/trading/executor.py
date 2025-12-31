"""
Polymarket Executor - Wrapper for py-clob-client
Handles order execution and position management via Polymarket CLOB API
"""
import os
from typing import Dict, Optional, List
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType
from app.core.logger import get_logger

logger = get_logger(__name__)


class PolymarketExecutor:
    """
    Executor for Polymarket trades using py-clob-client
    """
    
    def __init__(self):
        self.client: Optional[ClobClient] = None
        self._initialized = False
    
    def initialize(self) -> bool:
        """
        Initialize connection to Polymarket CLOB
        Returns True if successful, False otherwise
        """
        try:
            # Get credentials from environment
            private_key = os.getenv("POLYMARKET_PRIVATE_KEY")
            api_key = os.getenv("POLYMARKET_API_KEY")
            api_secret = os.getenv("POLYMARKET_API_SECRET")
            passphrase = os.getenv("POLYMARKET_PASSPHRASE")
            chain_id = int(os.getenv("POLYMARKET_CHAIN_ID", "137"))  # Polygon mainnet

            if not private_key:
                logger.warning("POLYMARKET_PRIVATE_KEY not set. Executor disabled.")
                return False

            # Check if API credentials are available
            has_api_creds = api_key and api_secret and passphrase

            # Initialize client with or without API credentials
            if has_api_creds:
                # Full initialization with API credentials for CLOB trading
                from py_clob_client.clob_types import ApiCreds

                api_creds = ApiCreds(
                    api_key=api_key,
                    api_secret=api_secret,
                    api_passphrase=passphrase
                )

                self.client = ClobClient(
                    key=private_key,
                    chain_id=chain_id,
                    host="https://clob.polymarket.com",
                    creds=api_creds
                )
                logger.info("Polymarket executor initialized with API credentials")
            else:
                # Basic initialization (limited functionality)
                self.client = ClobClient(
                    key=private_key,
                    chain_id=chain_id,
                    host="https://clob.polymarket.com"
                )
                logger.warning("Polymarket executor initialized WITHOUT API credentials - trading may be limited")

            self._initialized = True
            return True

        except Exception as e:
            logger.error(f"Failed to initialize Polymarket executor: {e}")
            self._initialized = False
            return False
    
    def is_ready(self) -> bool:
        """Check if executor is ready to trade"""
        return self._initialized and self.client is not None

    def reinitialize(self) -> bool:
        """
        Reinitialize the executor with new credentials.
        Call this after updating credentials in the environment.
        """
        self._initialized = False
        self.client = None
        return self.initialize()

    def get_wallet_address(self) -> str:
        """
        Get the wallet address associated with the private key.
        Returns empty string if not initialized.
        """
        if not self.is_ready() or not self.client:
            return ""

        try:
            # Try to get address from client
            if hasattr(self.client, 'address'):
                return self.client.address
            elif hasattr(self.client, 'get_address'):
                return self.client.get_address()
            elif hasattr(self.client, 'creds') and hasattr(self.client.creds, 'address'):
                return self.client.creds.address
            else:
                # Try to derive from private key
                private_key = os.getenv("POLYMARKET_PRIVATE_KEY", "")
                if private_key:
                    from eth_account import Account
                    account = Account.from_key(private_key)
                    return account.address
                return ""
        except Exception as e:
            logger.error(f"Failed to get wallet address: {e}")
            return ""
    
    def create_market_order(
        self,
        token_id: str,
        side: str,  # BUY or SELL
        amount: float,
        price: Optional[float] = None
    ) -> Dict:
        """
        Create a market order (executes immediately at best available price)
        
        Args:
            token_id: Market token ID
            side: BUY or SELL
            amount: Amount in shares
            price: Optional price limit (for safety)
        
        Returns:
            Order result dict with order_id, fill_price, status
        """
        if not self.is_ready():
            raise RuntimeError("Executor not initialized")
        
        try:
            # Create order args
            order_args = OrderArgs(
                token_id=token_id,
                price=price if price else (0.99 if side == "BUY" else 0.01),  # Market price
                size=amount,
                side=side.upper(),
                order_type=OrderType.FOK  # Fill or Kill for market orders
            )
            
            # Place order
            result = self.client.create_order(order_args)
            
            logger.info(f"Market order placed: {side} {amount} @ {token_id}")
            
            return {
                "order_id": result.get("orderID"),
                "status": "FILLED" if result.get("status") == "LIVE" else "PENDING",
                "fill_price": result.get("price"),
                "filled_amount": result.get("size"),
                "tx_hash": result.get("transactionHash")
            }
            
        except Exception as e:
            logger.error(f"Failed to create market order: {e}")
            return {
                "status": "FAILED",
                "error": str(e)
            }
    
    def create_limit_order(
        self,
        token_id: str,
        side: str,
        amount: float,
        price: float
    ) -> Dict:
        """
        Create a limit order (executes at specified price or better)
        
        Args:
            token_id: Market token ID
            side: BUY or SELL
            amount: Amount in shares
            price: Limit price
        
        Returns:
            Order result dict
        """
        if not self.is_ready():
            raise RuntimeError("Executor not initialized")
        
        try:
            order_args = OrderArgs(
                token_id=token_id,
                price=price,
                size=amount,
                side=side.upper(),
                order_type=OrderType.GTC  # Good Till Cancelled
            )
            
            result = self.client.create_order(order_args)
            
            logger.info(f"Limit order placed: {side} {amount} @ {price} for {token_id}")
            
            return {
                "order_id": result.get("orderID"),
                "status": "PENDING",
                "price": price,
                "amount": amount,
                "tx_hash": result.get("transactionHash")
            }
            
        except Exception as e:
            logger.error(f"Failed to create limit order: {e}")
            return {
                "status": "FAILED",
                "error": str(e)
            }
    
    def cancel_order(self, order_id: str) -> bool:
        """
        Cancel an open order
        
        Args:
            order_id: Order ID to cancel
        
        Returns:
            True if cancelled successfully
        """
        if not self.is_ready():
            raise RuntimeError("Executor not initialized")
        
        try:
            result = self.client.cancel_order(order_id)
            logger.info(f"Order cancelled: {order_id}")
            return result.get("status") == "CANCELLED"
        except Exception as e:
            logger.error(f"Failed to cancel order {order_id}: {e}")
            return False
    
    def get_order_status(self, order_id: str) -> Dict:
        """
        Get status of an order
        
        Args:
            order_id: Order ID
        
        Returns:
            Order status dict
        """
        if not self.is_ready():
            raise RuntimeError("Executor not initialized")
        
        try:
            result = self.client.get_order(order_id)
            return {
                "order_id": order_id,
                "status": result.get("status"),
                "filled_amount": result.get("sizeMatched", 0),
                "price": result.get("price")
            }
        except Exception as e:
            logger.error(f"Failed to get order status: {e}")
            return {"status": "UNKNOWN", "error": str(e)}
    
    def get_balance(self) -> float:
        """
        Get USDC balance
        
        Returns:
            Balance in USDC
        """
        if not self.is_ready():
            return 0.0
        
        try:
            balance = self.client.get_balance()
            return float(balance.get("balance", 0))
        except Exception as e:
            logger.error(f"Failed to get balance: {e}")
            return 0.0
    
    def get_positions(self) -> List[Dict]:
        """
        Get all open positions
        
        Returns:
            List of position dicts
        """
        if not self.is_ready():
            return []
        
        try:
            positions = self.client.get_positions()
            return [
                {
                    "token_id": p.get("asset_id"),
                    "market_id": p.get("market"),
                    "size": float(p.get("size", 0)),
                    "value": float(p.get("value", 0))
                }
                for p in positions
            ]
        except Exception as e:
            logger.error(f"Failed to get positions: {e}")
            return []
    
    def get_market_price(self, token_id: str) -> Optional[float]:
        """
        Get current market price for a token
        
        Args:
            token_id: Token ID
        
        Returns:
            Current price or None
        """
        if not self.is_ready():
            return None
        
        try:
            orderbook = self.client.get_order_book(token_id)
            
            # Get best bid/ask
            bids = orderbook.get("bids", [])
            asks = orderbook.get("asks", [])
            
            if not bids or not asks:
                return None
            
            best_bid = float(bids[0]["price"]) if bids else 0
            best_ask = float(asks[0]["price"]) if asks else 1
            
            # Return mid price
            return (best_bid + best_ask) / 2
            
        except Exception as e:
            logger.error(f"Failed to get market price: {e}")
            return None


# Singleton instance
executor = PolymarketExecutor()
