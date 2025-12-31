from typing import List, Dict, Optional
from dataclasses import dataclass, field
import json
import os

# Fee structure for Polymarket arbitrage
# These can be overridden via environment variables
DEFAULT_TAKER_FEE_BPS = int(os.getenv("ARB_TAKER_FEE_BPS", "100"))  # 1% (100 basis points)
DEFAULT_SLIPPAGE_PCT = float(os.getenv("ARB_SLIPPAGE_PCT", "0.5"))  # 0.5% expected slippage
DEFAULT_GAS_USD = float(os.getenv("ARB_GAS_USD", "0.50"))  # ~$0.50 gas on Polygon


def calculate_realistic_threshold(total_cost: float, market_count: int) -> float:
    """
    Calculate minimum sum(YES) threshold for profitable arbitrage after fees.

    Formula:
    - realistic_profit = theoretical_profit - total_fees
    - For profitable arb: sum(YES) - 1.0 > (fees / cost)

    Args:
        total_cost: Estimated cost to buy all NO positions
        market_count: Number of markets in the group

    Returns:
        Minimum threshold for sum(YES) prices to be profitable
    """
    if total_cost <= 0:
        return 1.02  # Fallback to static threshold

    # Calculate fees per position (we buy NO on each market)
    taker_fee = (DEFAULT_TAKER_FEE_BPS / 10000) * total_cost
    slippage = (DEFAULT_SLIPPAGE_PCT / 100) * total_cost
    gas_total = DEFAULT_GAS_USD * market_count  # Gas per transaction

    total_fees = taker_fee + slippage + gas_total

    # Minimum profit percentage to cover fees
    min_profit_pct = total_fees / total_cost if total_cost > 0 else 0.02

    # Add 10% safety buffer
    return 1.0 + min_profit_pct * 1.1


def calculate_realistic_profit(
    total_yes: float,
    total_cost: float,
    market_count: int
) -> tuple:
    """
    Calculate realistic profit after fees.

    Returns:
        Tuple of (theoretical_profit_pct, realistic_profit_pct, total_fees)
    """
    theoretical_profit_pct = (total_yes - 1.0) * 100

    # Calculate actual fees
    taker_fee = (DEFAULT_TAKER_FEE_BPS / 10000) * total_cost
    slippage = (DEFAULT_SLIPPAGE_PCT / 100) * total_cost
    gas_total = DEFAULT_GAS_USD * market_count

    total_fees = taker_fee + slippage + gas_total

    # Realistic profit = theoretical - fees
    theoretical_profit = total_yes - 1.0
    realistic_profit = theoretical_profit - (total_fees / total_cost if total_cost > 0 else 0)
    realistic_profit_pct = realistic_profit * 100

    return theoretical_profit_pct, max(0, realistic_profit_pct), total_fees


@dataclass
class ArbitrageOpportunity:
    event_id: str
    event_slug: str
    event_title: str
    market_count: int
    sum_yes_price: float
    max_pay_out: float
    total_cost: float
    profit_pct: float  # Realistic profit after fees
    markets: List[Dict]
    # New fields for transparency
    theoretical_profit_pct: float = 0.0  # Profit before fees
    estimated_fees: float = 0.0  # Total estimated fees in USD equivalent
    is_profitable_after_fees: bool = True

def calculate_negative_risk(markets: List[Dict]) -> List[ArbitrageOpportunity]:
    """
    Identify Negative Risk (Arbitrage) opportunities in grouped markets.
    Logic: In a Mutually Exclusive winner-take-all market, Sum(YES) should be 1.0.
    If Sum(YES) > 1.0 (e.g. 1.20), it implies Sum(NO) < (N-1).
    Buying NO on ALL outcomes guarantees profit.
    """
    
    # 1. Group markets by Event ID
    events: Dict[str, List[Dict]] = {}
    
    for market in markets:
        # Skip closed or invalid markets
        if market.get("closed") or not market.get("active"):
            continue
            
        # We need to find a way to group them. 
        # Usually 'event_id' is the key? Or 'slug' logic.
        # Let's check distinct identifiers.
        # Primary: 'conditionId' is unique. 'parentConditionId' might group? (Not reliably)
        # Best bet: Iterate 'events' array in the market object.
        
        market_events = market.get("events", [])
        if not market_events:
            continue
            
        # Assume the first event is the main one
        event = market_events[0]
        event_id = event.get("id")
        
        if not event_id:
            continue
            
        if event_id not in events:
            events[event_id] = []
            
        events[event_id].append(market)

    opportunities = []

    # 2. Analyze each Group
    for event_id, group in events.items():
        if len(group) < 2:
            continue
            
        # Check if they are mutually exclusive?
        # Heuristic: Check grouped market questions. "Winner 2024", "Who will win X?".
        # Or checking tags. But for now, we assume markets in the same event
        # with high-level question similarity are exclusive.
        # RISK: Some events have multiple independent questions.
        # Strict Filter: Group must check 'question' keyword overlap or rely on external knowledge.
        # BETTER: For now, we only flag them. User must verify exclusivity.
        # We can analyze 'description' or 'groupItemTitle'.

        # Calculate Sum YES
        total_yes = 0.0
        details = []
        
        valid_group = True
        
        for m in group:
            try:
                outcome_prices = json.loads(m.get("outcomePrices", "[]"))
                if len(outcome_prices) < 2:
                    continue
                yes_price = float(outcome_prices[0])
                total_yes += yes_price
                
                details.append({
                    "id": m.get("id"),
                    "question": m.get("question"),
                    "yes_price": yes_price,
                    "liquidity": float(m.get("liquidityNum") or 0)
                })
            except Exception:
                valid_group = False
                break
        
        if not valid_group:
            continue
            
        # Dynamic threshold based on realistic fee calculation
        # Replaces static 1.02 with fee-aware threshold
        estimated_cost = len(group) - total_yes
        dynamic_threshold = calculate_realistic_threshold(estimated_cost, len(group))

        if total_yes > dynamic_threshold:
            # Check liquidity - if any market is dead, arb is risky (can't sell/buy)
            min_liq = min([d["liquidity"] for d in details])
            if min_liq < 100: # Skip junk
                continue
                
            event_obj = group[0]["events"][0]

            # Realistic Profit Calculation for "Buy All NOs" including fees
            # Cost to buy 1 NO for each = (1 - Yes_i)
            # Total Cost = Sum(1 - Yes_i) = N - Sum(Yes_i)
            # Payoff = N - 1 (since 1 Yes wins, rest No wins)
            # Profit = Payoff - Cost = (N-1) - (N - Sum(Yes)) = Sum(Yes) - 1.

            total_cost = len(group) - total_yes
            theoretical_pct, realistic_pct, total_fees = calculate_realistic_profit(
                total_yes, total_cost, len(group)
            )

            opp = ArbitrageOpportunity(
                event_id=event_id,
                event_slug=event_obj.get("slug", ""),
                event_title=event_obj.get("title", "Unknown Event"),
                market_count=len(group),
                sum_yes_price=total_yes,
                max_pay_out=len(group) - 1,
                total_cost=total_cost,
                profit_pct=realistic_pct,  # Now uses realistic profit after fees
                markets=details,
                theoretical_profit_pct=theoretical_pct,
                estimated_fees=total_fees,
                is_profitable_after_fees=realistic_pct > 0
            )
            opportunities.append(opp)
            
    # Sort by profit
    opportunities.sort(key=lambda x: x.profit_pct, reverse=True)
    return opportunities
