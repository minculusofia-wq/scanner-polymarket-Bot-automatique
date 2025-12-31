'use client';

import { useState, useEffect, useCallback } from 'react';
import {
    Play, Pause, Square, AlertTriangle, Settings,
    TrendingUp, TrendingDown, DollarSign, Activity,
    X, Save, RotateCcw, ChevronDown, ChevronUp,
    Search, Check, XCircle, Clock, Zap,
    RefreshCw, Key, Wallet, Link2, Eye, EyeOff,
    CheckCircle, AlertCircle
} from 'lucide-react';

// ============ Types ============
interface BotStatus {
    state: 'STOPPED' | 'RUNNING' | 'PAUSED';
    mode: 'PAUSED' | 'SEMI_AUTO' | 'FULL_AUTO';
    running: boolean;
    open_positions: number;
    total_capital: number;
    executor_ready: boolean;
    balance: number;
    daily_pnl: number;
    enabled_strategies: string[];
    scan_stats: {
        total_scans: number;
        signals_found: number;
        trades_executed: number;
        last_scan: string | null;
    };
    pending_signals: number;
}

interface Position {
    id: number;
    strategy_name: string;
    market_id: string;
    market_question: string;
    side: string;
    entry_price: number;
    current_price: number;
    quantity: number;
    unrealized_pnl: number;
    unrealized_pnl_pct: number;
    stop_loss: number;
    take_profit: number;
    status: string;
    opened_at: string;
}

interface TradingSignal {
    strategy: string;
    market_id: string;
    market_question: string;
    side: string;
    price: number;
    confidence: 'HIGH' | 'MEDIUM' | 'LOW';
    score: number;
    reason: string;
    metadata: Record<string, any>;
    timestamp: string;
}

interface StrategyConfig {
    enabled: boolean;
    capital_allocated: number;
    description?: string;
    filters: Record<string, any>;
    position_sizing: Record<string, any>;
    exit_rules: Record<string, any>;
    limits: Record<string, number>;
    weights?: Record<string, number>;
}

interface BotSettings {
    bot: {
        bot_enabled: boolean;
        mode: string;
        total_capital: number;
        max_daily_loss_pct: number;
        max_positions: number;
        max_exposure_pct: number;
        scan_interval_seconds?: number;
        min_confidence?: string;
    };
    strategies: Record<string, StrategyConfig>;
}

interface StrategyMeta {
    name: string;
    display_name: string;
    emoji: string;
    color: string;
    risk_level: string;
    description_short: string;
    description: string;
}

interface CredentialsStatus {
    configured: boolean;
    has_private_key: boolean;
    has_api_credentials: boolean;
    connected: boolean;
    masked_key: string;
    masked_api_key: string;
    wallet_address: string;
    chain_id: number;
    chain_name: string;
}

// ============ Strategy Metadata ============
const STRATEGY_METADATA: Record<string, { emoji: string; color: string; name: string }> = {
    WHALE: { emoji: '🐋', color: 'indigo', name: 'Whale Tracker' },
    ARBITRAGE: { emoji: '🧩', color: 'green', name: 'Arbitrage' },
    FADE: { emoji: '🐻', color: 'rose', name: 'Fade / Contrarian' },
    MONTE_CARLO: { emoji: '📊', color: 'fuchsia', name: 'Monte Carlo' },
    VOLUME_SPIKE: { emoji: '📈', color: 'amber', name: 'Volume Spike' },
    COMBINED: { emoji: '🎯', color: 'sky', name: 'Multi-Factor' }
};

const ALL_STRATEGIES = ['WHALE', 'ARBITRAGE', 'FADE', 'MONTE_CARLO', 'VOLUME_SPIKE', 'COMBINED'];

// ============ Sub-components ============

// Bot Controls
function BotControls({
    status,
    onStart,
    onStop,
    onPause,
    onResume,
    onCloseAll,
    onScan,
    isScanning
}: {
    status: BotStatus;
    onStart: () => void;
    onStop: () => void;
    onPause: () => void;
    onResume: () => void;
    onCloseAll: () => void;
    onScan: () => void;
    isScanning: boolean;
}) {
    const stateColors = {
        STOPPED: 'bg-gray-500',
        RUNNING: 'bg-green-500',
        PAUSED: 'bg-yellow-500'
    };

    const modeLabels = {
        PAUSED: 'Mode Pause',
        SEMI_AUTO: 'Semi-Auto (Approbation)',
        FULL_AUTO: 'Full Auto'
    };

    return (
        <div className="bg-gradient-to-br from-slate-800/50 to-slate-900/50 rounded-xl p-5 border border-white/5">
            {/* Status Header */}
            <div className="flex items-center justify-between mb-4">
                <div className="flex items-center gap-3">
                    <div className={`w-3 h-3 rounded-full ${stateColors[status.state]} ${status.state === 'RUNNING' ? 'animate-pulse' : ''}`} />
                    <span className="text-lg font-bold text-white">
                        {status.state === 'STOPPED' && '🛑 Bot Arrêté'}
                        {status.state === 'RUNNING' && '🚀 Bot Actif'}
                        {status.state === 'PAUSED' && '⏸️ Bot en Pause'}
                    </span>
                </div>
                <div className="flex items-center gap-2">
                    <span className={`text-xs px-2 py-1 rounded ${status.executor_ready ? 'bg-green-500/20 text-green-400' : 'bg-red-500/20 text-red-400'}`}>
                        {status.executor_ready ? 'Polymarket ✓' : 'Non connecté'}
                    </span>
                    <span className="text-xs px-2 py-1 rounded bg-purple-500/20 text-purple-400">
                        {modeLabels[status.mode]}
                    </span>
                </div>
            </div>

            {/* Scan Stats */}
            {status.state === 'RUNNING' && (
                <div className="grid grid-cols-4 gap-2 mb-4 text-xs">
                    <div className="bg-slate-800/50 rounded-lg p-2 text-center">
                        <div className="text-gray-400">Scans</div>
                        <div className="text-white font-bold">{status.scan_stats.total_scans}</div>
                    </div>
                    <div className="bg-slate-800/50 rounded-lg p-2 text-center">
                        <div className="text-gray-400">Signaux</div>
                        <div className="text-white font-bold">{status.scan_stats.signals_found}</div>
                    </div>
                    <div className="bg-slate-800/50 rounded-lg p-2 text-center">
                        <div className="text-gray-400">Trades</div>
                        <div className="text-white font-bold">{status.scan_stats.trades_executed}</div>
                    </div>
                    <div className="bg-slate-800/50 rounded-lg p-2 text-center">
                        <div className="text-gray-400">En attente</div>
                        <div className="text-yellow-400 font-bold">{status.pending_signals}</div>
                    </div>
                </div>
            )}

            {/* Control Buttons */}
            <div className="flex gap-2 mb-4">
                {status.state === 'STOPPED' && (
                    <button
                        onClick={onStart}
                        className="flex-1 flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-green-500 hover:bg-green-400 text-white font-medium transition-all"
                    >
                        <Play className="w-4 h-4" />
                        Démarrer
                    </button>
                )}

                {status.state === 'RUNNING' && (
                    <>
                        <button
                            onClick={onScan}
                            disabled={isScanning}
                            className="flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-sky-500 hover:bg-sky-400 text-white font-medium transition-all disabled:opacity-50"
                        >
                            <Search className={`w-4 h-4 ${isScanning ? 'animate-spin' : ''}`} />
                            Scan
                        </button>
                        <button
                            onClick={onPause}
                            className="flex-1 flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-yellow-500 hover:bg-yellow-400 text-white font-medium transition-all"
                        >
                            <Pause className="w-4 h-4" />
                            Pause
                        </button>
                        <button
                            onClick={onStop}
                            className="flex-1 flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-red-500/20 hover:bg-red-500 text-red-400 hover:text-white font-medium transition-all border border-red-500/30"
                        >
                            <Square className="w-4 h-4" />
                            Stop
                        </button>
                    </>
                )}

                {status.state === 'PAUSED' && (
                    <>
                        <button
                            onClick={onResume}
                            className="flex-1 flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-green-500 hover:bg-green-400 text-white font-medium transition-all"
                        >
                            <Play className="w-4 h-4" />
                            Reprendre
                        </button>
                        <button
                            onClick={onStop}
                            className="flex-1 flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-red-500/20 hover:bg-red-500 text-red-400 hover:text-white font-medium transition-all border border-red-500/30"
                        >
                            <Square className="w-4 h-4" />
                            Stop
                        </button>
                    </>
                )}
            </div>

            {/* Emergency Button */}
            {status.open_positions > 0 && (
                <button
                    onClick={onCloseAll}
                    className="w-full flex items-center justify-center gap-2 px-4 py-3 rounded-lg bg-red-600 hover:bg-red-500 text-white font-bold transition-all"
                >
                    <AlertTriangle className="w-5 h-5" />
                    FERMER TOUTES LES POSITIONS ({status.open_positions})
                </button>
            )}
        </div>
    );
}

// Capital Stats
function CapitalStats({ status }: { status: BotStatus }) {
    const pnlColor = status.daily_pnl >= 0 ? 'text-green-400' : 'text-red-400';
    const pnlBg = status.daily_pnl >= 0 ? 'bg-green-500/10' : 'bg-red-500/10';
    const PnlIcon = status.daily_pnl >= 0 ? TrendingUp : TrendingDown;

    return (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="bg-gradient-to-br from-slate-800/50 to-slate-900/50 rounded-xl p-4 border border-white/5">
                <div className="flex items-center gap-2 mb-1">
                    <DollarSign className="w-4 h-4 text-sky-400" />
                    <span className="text-sm text-gray-400">Capital Total</span>
                </div>
                <div className="text-xl font-bold text-white">{status.total_capital.toFixed(2)} USDC</div>
            </div>

            <div className="bg-gradient-to-br from-slate-800/50 to-slate-900/50 rounded-xl p-4 border border-white/5">
                <div className="flex items-center gap-2 mb-1">
                    <DollarSign className="w-4 h-4 text-purple-400" />
                    <span className="text-sm text-gray-400">Balance Wallet</span>
                </div>
                <div className="text-xl font-bold text-white">{status.balance.toFixed(2)} USDC</div>
            </div>

            <div className={`${pnlBg} rounded-xl p-4 border border-white/5`}>
                <div className="flex items-center gap-2 mb-1">
                    <PnlIcon className={`w-4 h-4 ${pnlColor}`} />
                    <span className="text-sm text-gray-400">P&L Aujourd'hui</span>
                </div>
                <div className={`text-xl font-bold ${pnlColor}`}>
                    {status.daily_pnl >= 0 ? '+' : ''}{status.daily_pnl.toFixed(2)} USDC
                </div>
            </div>

            <div className="bg-gradient-to-br from-slate-800/50 to-slate-900/50 rounded-xl p-4 border border-white/5">
                <div className="flex items-center gap-2 mb-1">
                    <Activity className="w-4 h-4 text-yellow-400" />
                    <span className="text-sm text-gray-400">Positions Ouvertes</span>
                </div>
                <div className="text-xl font-bold text-white">{status.open_positions}</div>
            </div>
        </div>
    );
}

// Signal Card for pending signals
function SignalCard({
    signal,
    onApprove,
    onReject
}: {
    signal: TradingSignal;
    onApprove: () => void;
    onReject: () => void;
}) {
    const meta = STRATEGY_METADATA[signal.strategy] || { emoji: '📊', color: 'gray', name: signal.strategy };
    const confidenceColors = {
        HIGH: 'bg-green-500/20 text-green-400',
        MEDIUM: 'bg-yellow-500/20 text-yellow-400',
        LOW: 'bg-gray-500/20 text-gray-400'
    };

    return (
        <div className="bg-gradient-to-br from-slate-800/50 to-slate-900/50 rounded-xl p-4 border border-white/5">
            <div className="flex items-start justify-between mb-3">
                <div>
                    <span className={`text-xs px-2 py-0.5 rounded font-medium bg-${meta.color}-500/20 text-${meta.color}-400`}>
                        {meta.emoji} {meta.name}
                    </span>
                    <h4 className="text-sm font-medium text-white mt-2 line-clamp-2">
                        {signal.market_question}
                    </h4>
                </div>
                <div className="flex flex-col items-end gap-1">
                    <span className={`px-2 py-1 rounded text-xs font-bold ${signal.side === 'YES' ? 'bg-green-500/20 text-green-400' : 'bg-red-500/20 text-red-400'}`}>
                        {signal.side}
                    </span>
                    <span className={`px-2 py-0.5 rounded text-xs ${confidenceColors[signal.confidence]}`}>
                        {signal.confidence}
                    </span>
                </div>
            </div>

            <div className="text-xs text-gray-400 mb-3">
                {signal.reason}
            </div>

            <div className="grid grid-cols-2 gap-2 mb-3 text-xs">
                <div>
                    <span className="text-gray-500">Prix</span>
                    <div className="text-white font-mono">{(signal.price * 100).toFixed(0)}¢</div>
                </div>
                <div>
                    <span className="text-gray-500">Score</span>
                    <div className="text-white font-mono">{signal.score.toFixed(0)}/100</div>
                </div>
            </div>

            <div className="flex gap-2">
                <button
                    onClick={onApprove}
                    className="flex-1 flex items-center justify-center gap-1 px-3 py-1.5 rounded-lg bg-green-500/20 hover:bg-green-500 text-green-400 hover:text-white text-xs font-medium transition-all border border-green-500/30"
                >
                    <Check className="w-3 h-3" />
                    Approuver
                </button>
                <button
                    onClick={onReject}
                    className="flex-1 flex items-center justify-center gap-1 px-3 py-1.5 rounded-lg bg-red-500/20 hover:bg-red-500 text-red-400 hover:text-white text-xs font-medium transition-all border border-red-500/30"
                >
                    <XCircle className="w-3 h-3" />
                    Rejeter
                </button>
            </div>
        </div>
    );
}

// Position Card
function PositionCard({ position, onClose }: { position: Position; onClose: () => void }) {
    const pnlColor = position.unrealized_pnl >= 0 ? 'text-green-400' : 'text-red-400';
    const pnlBg = position.unrealized_pnl >= 0 ? 'bg-green-500/10' : 'bg-red-500/10';
    const meta = STRATEGY_METADATA[position.strategy_name] || { emoji: '📊', color: 'gray', name: position.strategy_name };

    return (
        <div className={`${pnlBg} rounded-xl p-4 border border-white/5`}>
            <div className="flex items-start justify-between mb-3">
                <div>
                    <span className={`text-xs px-2 py-0.5 rounded font-medium bg-${meta.color}-500/20 text-${meta.color}-400`}>
                        {meta.emoji} {meta.name}
                    </span>
                    <h4 className="text-sm font-medium text-white mt-2 line-clamp-2">
                        {position.market_question}
                    </h4>
                </div>
                <span className={`px-2 py-1 rounded text-xs font-bold ${position.side === 'YES' ? 'bg-green-500/20 text-green-400' : 'bg-red-500/20 text-red-400'}`}>
                    {position.side}
                </span>
            </div>

            <div className="grid grid-cols-3 gap-2 mb-3 text-xs">
                <div>
                    <span className="text-gray-500">Entry</span>
                    <div className="text-white font-mono">{(position.entry_price * 100).toFixed(0)}¢</div>
                </div>
                <div>
                    <span className="text-gray-500">Current</span>
                    <div className="text-white font-mono">{(position.current_price * 100).toFixed(0)}¢</div>
                </div>
                <div>
                    <span className="text-gray-500">P&L</span>
                    <div className={`font-bold ${pnlColor}`}>
                        {position.unrealized_pnl >= 0 ? '+' : ''}{position.unrealized_pnl.toFixed(2)} ({position.unrealized_pnl_pct.toFixed(1)}%)
                    </div>
                </div>
            </div>

            <div className="flex gap-2">
                <button
                    onClick={onClose}
                    className="flex-1 px-3 py-1.5 rounded-lg bg-red-500/20 hover:bg-red-500 text-red-400 hover:text-white text-xs font-medium transition-all border border-red-500/30"
                >
                    Fermer Position
                </button>
            </div>
        </div>
    );
}

// Strategy Config Card (collapsible)
function StrategyConfigCard({
    name,
    config,
    onChange
}: {
    name: string;
    config: StrategyConfig;
    onChange: (config: StrategyConfig) => void;
}) {
    const [isOpen, setIsOpen] = useState(false);
    const meta = STRATEGY_METADATA[name] || { emoji: '📊', color: 'gray', name: name };

    const colorClasses: Record<string, string> = {
        indigo: 'border-indigo-500/30',
        green: 'border-green-500/30',
        rose: 'border-rose-500/30',
        fuchsia: 'border-fuchsia-500/30',
        amber: 'border-amber-500/30',
        sky: 'border-sky-500/30',
        gray: 'border-white/10'
    };

    return (
        <div className={`rounded-xl border ${colorClasses[meta.color] || 'border-white/10'} bg-slate-900/50 overflow-hidden`}>
            {/* Header */}
            <div
                className="flex items-center justify-between p-4 cursor-pointer hover:bg-white/5 transition-colors"
                onClick={() => setIsOpen(!isOpen)}
            >
                <div className="flex items-center gap-3">
                    <input
                        type="checkbox"
                        checked={config.enabled}
                        onChange={(e) => {
                            e.stopPropagation();
                            onChange({ ...config, enabled: e.target.checked });
                        }}
                        className="w-5 h-5"
                    />
                    <span className="text-white font-medium">{meta.emoji} {meta.name}</span>
                </div>
                <div className="flex items-center gap-3">
                    <span className="text-sm text-gray-400">{config.capital_allocated} USDC</span>
                    {isOpen ? <ChevronUp className="w-4 h-4 text-gray-400" /> : <ChevronDown className="w-4 h-4 text-gray-400" />}
                </div>
            </div>

            {/* Expanded Content */}
            {isOpen && (
                <div className="p-4 border-t border-white/5 space-y-4">
                    {/* Description */}
                    {config.description && (
                        <p className="text-xs text-gray-400 italic">{config.description}</p>
                    )}

                    {/* Capital Allocated */}
                    <div>
                        <label className="text-xs text-gray-400 block mb-1">Capital Alloué (USDC)</label>
                        <input
                            type="number"
                            value={config.capital_allocated}
                            onChange={(e) => onChange({ ...config, capital_allocated: Number(e.target.value) })}
                            className="w-full bg-slate-800 border border-white/10 rounded-lg p-2 text-white text-sm"
                        />
                    </div>

                    {/* Position Sizing */}
                    <div className="grid grid-cols-2 gap-3">
                        <div>
                            <label className="text-xs text-gray-400 block mb-1">Taille Position (USDC)</label>
                            <input
                                type="number"
                                value={config.position_sizing?.amount || 0}
                                onChange={(e) => onChange({
                                    ...config,
                                    position_sizing: { ...config.position_sizing, amount: Number(e.target.value) }
                                })}
                                className="w-full bg-slate-800 border border-white/10 rounded-lg p-2 text-white text-sm"
                            />
                        </div>
                        <div>
                            <label className="text-xs text-gray-400 block mb-1">Max par Marché</label>
                            <input
                                type="number"
                                value={config.position_sizing?.max_per_market || 0}
                                onChange={(e) => onChange({
                                    ...config,
                                    position_sizing: { ...config.position_sizing, max_per_market: Number(e.target.value) }
                                })}
                                className="w-full bg-slate-800 border border-white/10 rounded-lg p-2 text-white text-sm"
                            />
                        </div>
                    </div>

                    {/* Exit Rules */}
                    <div className="grid grid-cols-3 gap-3">
                        <div>
                            <label className="text-xs text-gray-400 block mb-1">Take Profit %</label>
                            <input
                                type="number"
                                value={config.exit_rules?.take_profit_pct || 0}
                                onChange={(e) => onChange({
                                    ...config,
                                    exit_rules: { ...config.exit_rules, take_profit_pct: Number(e.target.value) }
                                })}
                                className="w-full bg-slate-800 border border-white/10 rounded-lg p-2 text-white text-sm"
                            />
                        </div>
                        <div>
                            <label className="text-xs text-gray-400 block mb-1">Stop Loss %</label>
                            <input
                                type="number"
                                value={config.exit_rules?.stop_loss_pct || 0}
                                onChange={(e) => onChange({
                                    ...config,
                                    exit_rules: { ...config.exit_rules, stop_loss_pct: Number(e.target.value) }
                                })}
                                className="w-full bg-slate-800 border border-white/10 rounded-lg p-2 text-white text-sm"
                            />
                        </div>
                        <div>
                            <label className="text-xs text-gray-400 block mb-1">Trailing Stop %</label>
                            <input
                                type="number"
                                value={config.exit_rules?.trailing_stop_pct || 0}
                                onChange={(e) => onChange({
                                    ...config,
                                    exit_rules: { ...config.exit_rules, trailing_stop_pct: Number(e.target.value) }
                                })}
                                className="w-full bg-slate-800 border border-white/10 rounded-lg p-2 text-white text-sm"
                            />
                        </div>
                    </div>

                    {/* Limits */}
                    <div>
                        <label className="text-xs text-gray-400 block mb-1">Max Trades/Jour</label>
                        <input
                            type="number"
                            value={config.limits?.max_trades_per_day || 0}
                            onChange={(e) => onChange({
                                ...config,
                                limits: { ...config.limits, max_trades_per_day: Number(e.target.value) }
                            })}
                            className="w-full bg-slate-800 border border-white/10 rounded-lg p-2 text-white text-sm"
                        />
                    </div>
                </div>
            )}
        </div>
    );
}

// ============ Main Trading Bot Panel ============
export default function TradingBotPanel() {
    const [status, setStatus] = useState<BotStatus>({
        state: 'STOPPED',
        mode: 'PAUSED',
        running: false,
        open_positions: 0,
        total_capital: 0,
        executor_ready: false,
        balance: 0,
        daily_pnl: 0,
        enabled_strategies: [],
        scan_stats: { total_scans: 0, signals_found: 0, trades_executed: 0, last_scan: null },
        pending_signals: 0
    });
    const [positions, setPositions] = useState<Position[]>([]);
    const [pendingSignals, setPendingSignals] = useState<TradingSignal[]>([]);
    const [settings, setSettings] = useState<BotSettings | null>(null);
    const [showSettings, setShowSettings] = useState(false);
    const [isLoading, setIsLoading] = useState(true);
    const [isScanning, setIsScanning] = useState(false);

    // Credentials state
    const [credentials, setCredentials] = useState<CredentialsStatus | null>(null);
    const [showCredentialsModal, setShowCredentialsModal] = useState(false);
    const [privateKeyInput, setPrivateKeyInput] = useState('');
    const [apiKeyInput, setApiKeyInput] = useState('');
    const [apiSecretInput, setApiSecretInput] = useState('');
    const [passphraseInput, setPassphraseInput] = useState('');
    const [showPrivateKey, setShowPrivateKey] = useState(false);
    const [showApiSecret, setShowApiSecret] = useState(false);
    const [isSavingCredentials, setIsSavingCredentials] = useState(false);
    const [isTestingCredentials, setIsTestingCredentials] = useState(false);
    const [credentialsError, setCredentialsError] = useState<string | null>(null);
    const [credentialsSuccess, setCredentialsSuccess] = useState<string | null>(null);

    // Fetch status
    const fetchStatus = useCallback(async () => {
        try {
            const response = await fetch('/api/bot/status');
            if (response.ok) {
                const data = await response.json();
                setStatus(data);
            }
        } catch (err) {
            console.error('Failed to fetch bot status:', err);
        }
    }, []);

    // Fetch positions
    const fetchPositions = useCallback(async () => {
        try {
            const response = await fetch('/api/bot/positions');
            if (response.ok) {
                const data = await response.json();
                setPositions(data.positions || []);
            }
        } catch (err) {
            console.error('Failed to fetch positions:', err);
        }
    }, []);

    // Fetch pending signals
    const fetchPendingSignals = useCallback(async () => {
        try {
            const response = await fetch('/api/bot/signals');
            if (response.ok) {
                const data = await response.json();
                setPendingSignals(data.signals || []);
            }
        } catch (err) {
            console.error('Failed to fetch pending signals:', err);
        }
    }, []);

    // Fetch settings
    const fetchSettings = useCallback(async () => {
        try {
            const response = await fetch('/api/bot/settings');
            if (response.ok) {
                const data = await response.json();
                setSettings(data);
            }
        } catch (err) {
            console.error('Failed to fetch settings:', err);
        } finally {
            setIsLoading(false);
        }
    }, []);

    // Fetch credentials status
    const fetchCredentials = useCallback(async () => {
        try {
            const response = await fetch('/api/bot/credentials');
            if (response.ok) {
                const data = await response.json();
                setCredentials(data);
            }
        } catch (err) {
            console.error('Failed to fetch credentials:', err);
        }
    }, []);

    // Save credentials
    const saveCredentials = async () => {
        // Check if at least one field has been filled
        const hasPrivateKey = privateKeyInput.trim().length > 0;
        const hasApiKey = apiKeyInput.trim().length > 0;
        const hasApiSecret = apiSecretInput.trim().length > 0;
        const hasPassphrase = passphraseInput.trim().length > 0;

        if (!hasPrivateKey && !hasApiKey && !hasApiSecret && !hasPassphrase) {
            setCredentialsError('Veuillez entrer au moins un credential');
            return;
        }

        setIsSavingCredentials(true);
        setCredentialsError(null);
        setCredentialsSuccess(null);

        try {
            const payload: any = { chain_id: 137 };
            if (hasPrivateKey) payload.private_key = privateKeyInput;
            if (hasApiKey) payload.api_key = apiKeyInput;
            if (hasApiSecret) payload.api_secret = apiSecretInput;
            if (hasPassphrase) payload.passphrase = passphraseInput;

            const response = await fetch('/api/bot/credentials', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });

            const data = await response.json();

            if (response.ok && data.status === 'success') {
                setCredentialsSuccess('Credentials sauvegardés avec succès!');
                setPrivateKeyInput('');
                setApiKeyInput('');
                setApiSecretInput('');
                setPassphraseInput('');
                fetchCredentials();
                fetchStatus();
            } else {
                setCredentialsError(data.detail || 'Erreur lors de la sauvegarde');
            }
        } catch (err) {
            setCredentialsError('Erreur de connexion au serveur');
        } finally {
            setIsSavingCredentials(false);
        }
    };

    // Test credentials
    const testCredentials = async () => {
        setIsTestingCredentials(true);
        setCredentialsError(null);
        setCredentialsSuccess(null);

        try {
            const response = await fetch('/api/bot/credentials/test', {
                method: 'POST'
            });

            const data = await response.json();

            if (data.success) {
                setCredentialsSuccess(`Connexion réussie! Balance: ${data.balance?.toFixed(2) || 0} USDC`);
                fetchCredentials();
            } else {
                setCredentialsError(data.error || 'Échec du test de connexion');
            }
        } catch (err) {
            setCredentialsError('Erreur de connexion au serveur');
        } finally {
            setIsTestingCredentials(false);
        }
    };

    // Initial fetch
    useEffect(() => {
        fetchStatus();
        fetchPositions();
        fetchPendingSignals();
        fetchSettings();
        fetchCredentials();
    }, [fetchStatus, fetchPositions, fetchPendingSignals, fetchSettings, fetchCredentials]);

    // Polling
    useEffect(() => {
        const interval = setInterval(() => {
            fetchStatus();
            fetchPositions();
            fetchPendingSignals();
        }, 5000);
        return () => clearInterval(interval);
    }, [fetchStatus, fetchPositions, fetchPendingSignals]);

    // Bot Control Actions
    const startBot = async () => {
        try {
            await fetch('/api/bot/start', { method: 'POST' });
            fetchStatus();
        } catch (err) {
            console.error('Failed to start bot:', err);
        }
    };

    const stopBot = async () => {
        try {
            await fetch('/api/bot/stop', { method: 'POST' });
            fetchStatus();
        } catch (err) {
            console.error('Failed to stop bot:', err);
        }
    };

    const pauseBot = async () => {
        try {
            await fetch('/api/bot/pause', { method: 'POST' });
            fetchStatus();
        } catch (err) {
            console.error('Failed to pause bot:', err);
        }
    };

    const resumeBot = async () => {
        try {
            await fetch('/api/bot/resume', { method: 'POST' });
            fetchStatus();
        } catch (err) {
            console.error('Failed to resume bot:', err);
        }
    };

    const triggerScan = async () => {
        setIsScanning(true);
        try {
            const response = await fetch('/api/bot/scan', { method: 'POST' });
            if (response.ok) {
                fetchPendingSignals();
                fetchStatus();
            }
        } catch (err) {
            console.error('Failed to trigger scan:', err);
        } finally {
            setIsScanning(false);
        }
    };

    const closeAllPositions = async () => {
        if (!confirm('⚠️ Êtes-vous sûr de vouloir fermer TOUTES les positions ?')) return;
        try {
            await fetch('/api/bot/emergency/close-all', { method: 'POST' });
            fetchPositions();
            fetchStatus();
        } catch (err) {
            console.error('Failed to close all positions:', err);
        }
    };

    const closePosition = async (positionId: number) => {
        if (!confirm('Fermer cette position ?')) return;
        try {
            await fetch(`/api/bot/positions/${positionId}/close`, { method: 'POST' });
            fetchPositions();
        } catch (err) {
            console.error('Failed to close position:', err);
        }
    };

    const approveSignal = async (marketId: string) => {
        try {
            await fetch(`/api/bot/signals/${marketId}/approve`, { method: 'POST' });
            fetchPendingSignals();
            fetchPositions();
            fetchStatus();
        } catch (err) {
            console.error('Failed to approve signal:', err);
        }
    };

    const rejectSignal = async (marketId: string) => {
        try {
            await fetch(`/api/bot/signals/${marketId}/reject`, { method: 'POST' });
            fetchPendingSignals();
        } catch (err) {
            console.error('Failed to reject signal:', err);
        }
    };

    // Save Settings
    const saveSettings = async () => {
        if (!settings) return;
        try {
            await fetch('/api/bot/settings', {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(settings)
            });
            setShowSettings(false);
        } catch (err) {
            console.error('Failed to save settings:', err);
        }
    };

    if (isLoading) {
        return (
            <div className="flex items-center justify-center py-20">
                <div className="w-8 h-8 border-2 border-sky-500 border-t-transparent rounded-full animate-spin" />
            </div>
        );
    }

    return (
        <div className="space-y-6">
            {/* Header */}
            <div className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                    <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-emerald-500 to-emerald-700 flex items-center justify-center">
                        <Zap className="w-5 h-5 text-white" />
                    </div>
                    <div>
                        <h2 className="text-xl font-bold text-white">🤖 Trading Bot</h2>
                        <p className="text-sm text-gray-400">
                            {status.enabled_strategies.length} stratégies actives
                        </p>
                    </div>
                </div>
                <div className="flex items-center gap-2">
                    {/* Credentials Button */}
                    <button
                        onClick={() => setShowCredentialsModal(true)}
                        className={`flex items-center gap-2 px-4 py-2 rounded-lg border transition-colors ${
                            credentials?.connected
                                ? 'bg-green-500/10 border-green-500/30 hover:bg-green-500/20'
                                : 'bg-orange-500/10 border-orange-500/30 hover:bg-orange-500/20'
                        }`}
                    >
                        {credentials?.connected ? (
                            <Wallet className="w-4 h-4 text-green-400" />
                        ) : (
                            <Key className="w-4 h-4 text-orange-400" />
                        )}
                        <span className={`text-sm ${credentials?.connected ? 'text-green-400' : 'text-orange-400'}`}>
                            {credentials?.connected ? 'Connecté' : 'Credentials'}
                        </span>
                    </button>

                    {/* Settings Button */}
                    <button
                        onClick={() => setShowSettings(true)}
                        className="flex items-center gap-2 px-4 py-2 rounded-lg bg-white/5 hover:bg-white/10 border border-white/5 transition-colors"
                    >
                        <Settings className="w-4 h-4 text-gray-400" />
                        <span className="text-gray-400 text-sm">Configuration</span>
                    </button>
                </div>
            </div>

            {/* Capital Stats */}
            <CapitalStats status={status} />

            {/* Bot Controls */}
            <BotControls
                status={status}
                onStart={startBot}
                onStop={stopBot}
                onPause={pauseBot}
                onResume={resumeBot}
                onCloseAll={closeAllPositions}
                onScan={triggerScan}
                isScanning={isScanning}
            />

            {/* Pending Signals (SEMI_AUTO mode) */}
            {pendingSignals.length > 0 && (
                <div>
                    <h3 className="text-lg font-bold text-white mb-4 flex items-center gap-2">
                        <Clock className="w-5 h-5 text-yellow-400" />
                        Signaux en Attente ({pendingSignals.length})
                    </h3>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                        {pendingSignals.map((signal) => (
                            <SignalCard
                                key={signal.market_id}
                                signal={signal}
                                onApprove={() => approveSignal(signal.market_id)}
                                onReject={() => rejectSignal(signal.market_id)}
                            />
                        ))}
                    </div>
                </div>
            )}

            {/* Positions */}
            {positions.length > 0 && (
                <div>
                    <h3 className="text-lg font-bold text-white mb-4">Positions Ouvertes</h3>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                        {positions.map((position) => (
                            <PositionCard
                                key={position.id}
                                position={position}
                                onClose={() => closePosition(position.id)}
                            />
                        ))}
                    </div>
                </div>
            )}

            {/* Empty State */}
            {positions.length === 0 && pendingSignals.length === 0 && status.state === 'RUNNING' && (
                <div className="text-center py-10 text-gray-500">
                    <Activity className="w-12 h-12 mx-auto mb-3 opacity-50" />
                    <p>Aucune position ouverte</p>
                    <p className="text-sm">Le bot recherche des opportunités...</p>
                </div>
            )}

            {/* Credentials Modal */}
            {showCredentialsModal && (
                <div className="fixed inset-0 bg-black/60 backdrop-blur-sm z-50 flex items-center justify-center p-4">
                    <div className="bg-gradient-to-br from-slate-900 to-slate-800 rounded-2xl w-full max-w-lg border border-white/10 shadow-2xl max-h-[90vh] overflow-y-auto">
                        {/* Header */}
                        <div className="flex items-center justify-between p-6 border-b border-white/10 sticky top-0 bg-slate-900/95 backdrop-blur z-10">
                            <div className="flex items-center gap-3">
                                <div className="w-10 h-10 rounded-xl bg-orange-500/20 flex items-center justify-center">
                                    <Key className="w-5 h-5 text-orange-400" />
                                </div>
                                <div>
                                    <h2 className="text-xl font-bold text-white">Credentials Polymarket</h2>
                                    <p className="text-sm text-gray-400">Connexion Web3 + API pour le trading</p>
                                </div>
                            </div>
                            <button
                                onClick={() => {
                                    setShowCredentialsModal(false);
                                    setCredentialsError(null);
                                    setCredentialsSuccess(null);
                                    setPrivateKeyInput('');
                                    setApiKeyInput('');
                                    setApiSecretInput('');
                                    setPassphraseInput('');
                                }}
                                className="p-2 rounded-lg hover:bg-white/10 transition-colors"
                            >
                                <X className="w-5 h-5 text-gray-400" />
                            </button>
                        </div>

                        {/* Content */}
                        <div className="p-6 space-y-6">
                            {/* Current Status */}
                            <div className="space-y-3">
                                <h3 className="text-sm font-semibold text-sky-400 uppercase tracking-wider flex items-center gap-2">
                                    <Link2 className="w-4 h-4" />
                                    Statut de Connexion
                                </h3>
                                <div className="bg-slate-800/50 rounded-xl p-4 border border-white/5">
                                    <div className="flex items-center justify-between mb-3">
                                        <span className="text-gray-400">État global</span>
                                        <span className={`flex items-center gap-2 px-2 py-1 rounded-lg text-sm font-medium ${
                                            credentials?.configured
                                                ? 'bg-green-500/20 text-green-400'
                                                : 'bg-red-500/20 text-red-400'
                                        }`}>
                                            {credentials?.configured ? (
                                                <>
                                                    <CheckCircle className="w-4 h-4" />
                                                    Configuré
                                                </>
                                            ) : (
                                                <>
                                                    <AlertCircle className="w-4 h-4" />
                                                    Incomplet
                                                </>
                                            )}
                                        </span>
                                    </div>

                                    <div className="flex items-center justify-between mb-3">
                                        <span className="text-gray-400">Clé Privée</span>
                                        <span className={`text-sm ${credentials?.has_private_key ? 'text-green-400' : 'text-red-400'}`}>
                                            {credentials?.has_private_key ? '✓ Configurée' : '✗ Manquante'}
                                        </span>
                                    </div>

                                    <div className="flex items-center justify-between mb-3">
                                        <span className="text-gray-400">API Credentials</span>
                                        <span className={`text-sm ${credentials?.has_api_credentials ? 'text-green-400' : 'text-red-400'}`}>
                                            {credentials?.has_api_credentials ? '✓ Configurés' : '✗ Manquants'}
                                        </span>
                                    </div>

                                    {credentials?.wallet_address && (
                                        <div className="flex items-center justify-between mb-3">
                                            <span className="text-gray-400">Wallet</span>
                                            <span className="font-mono text-sm text-white">
                                                {credentials.wallet_address.slice(0, 6)}...{credentials.wallet_address.slice(-4)}
                                            </span>
                                        </div>
                                    )}

                                    <div className="flex items-center justify-between">
                                        <span className="text-gray-400">Réseau</span>
                                        <span className="text-white">{credentials?.chain_name || 'Polygon'}</span>
                                    </div>
                                </div>
                            </div>

                            {/* Private Key Input */}
                            <div className="space-y-3">
                                <h3 className="text-sm font-semibold text-orange-400 uppercase tracking-wider flex items-center gap-2">
                                    <Key className="w-4 h-4" />
                                    Clé Privée MetaMask
                                </h3>
                                <div className="relative">
                                    <input
                                        type={showPrivateKey ? 'text' : 'password'}
                                        value={privateKeyInput}
                                        onChange={(e) => setPrivateKeyInput(e.target.value)}
                                        placeholder={credentials?.masked_key || '0x... (64 caractères hex)'}
                                        className="w-full bg-slate-800 border border-white/10 rounded-lg p-3 pr-12 text-white font-mono text-sm focus:outline-none focus:border-orange-500/50"
                                    />
                                    <button
                                        onClick={() => setShowPrivateKey(!showPrivateKey)}
                                        className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-400 hover:text-white transition-colors"
                                    >
                                        {showPrivateKey ? <EyeOff className="w-5 h-5" /> : <Eye className="w-5 h-5" />}
                                    </button>
                                </div>
                            </div>

                            {/* API Credentials */}
                            <div className="space-y-3">
                                <h3 className="text-sm font-semibold text-purple-400 uppercase tracking-wider flex items-center gap-2">
                                    <Wallet className="w-4 h-4" />
                                    Polymarket API Credentials
                                </h3>

                                {/* API Key */}
                                <div>
                                    <label className="text-xs text-gray-400 block mb-1">API Key</label>
                                    <input
                                        type="text"
                                        value={apiKeyInput}
                                        onChange={(e) => setApiKeyInput(e.target.value)}
                                        placeholder={credentials?.masked_api_key || 'Votre API Key...'}
                                        className="w-full bg-slate-800 border border-white/10 rounded-lg p-3 text-white font-mono text-sm focus:outline-none focus:border-purple-500/50"
                                    />
                                </div>

                                {/* API Secret */}
                                <div>
                                    <label className="text-xs text-gray-400 block mb-1">API Secret</label>
                                    <div className="relative">
                                        <input
                                            type={showApiSecret ? 'text' : 'password'}
                                            value={apiSecretInput}
                                            onChange={(e) => setApiSecretInput(e.target.value)}
                                            placeholder="Votre API Secret..."
                                            className="w-full bg-slate-800 border border-white/10 rounded-lg p-3 pr-12 text-white font-mono text-sm focus:outline-none focus:border-purple-500/50"
                                        />
                                        <button
                                            onClick={() => setShowApiSecret(!showApiSecret)}
                                            className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-400 hover:text-white transition-colors"
                                        >
                                            {showApiSecret ? <EyeOff className="w-5 h-5" /> : <Eye className="w-5 h-5" />}
                                        </button>
                                    </div>
                                </div>

                                {/* Passphrase */}
                                <div>
                                    <label className="text-xs text-gray-400 block mb-1">Passphrase</label>
                                    <input
                                        type="password"
                                        value={passphraseInput}
                                        onChange={(e) => setPassphraseInput(e.target.value)}
                                        placeholder="Votre Passphrase..."
                                        className="w-full bg-slate-800 border border-white/10 rounded-lg p-3 text-white font-mono text-sm focus:outline-none focus:border-purple-500/50"
                                    />
                                </div>

                                <p className="text-xs text-gray-500">
                                    ⚠️ Ces credentials seront stockés localement dans le fichier .env du backend.
                                </p>
                            </div>

                            {/* Error/Success Messages */}
                            {credentialsError && (
                                <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/30 text-red-400 text-sm flex items-center gap-2">
                                    <AlertCircle className="w-4 h-4 flex-shrink-0" />
                                    {credentialsError}
                                </div>
                            )}

                            {credentialsSuccess && (
                                <div className="p-3 rounded-lg bg-green-500/10 border border-green-500/30 text-green-400 text-sm flex items-center gap-2">
                                    <CheckCircle className="w-4 h-4 flex-shrink-0" />
                                    {credentialsSuccess}
                                </div>
                            )}

                            {/* Action Buttons */}
                            <div className="flex gap-3">
                                <button
                                    onClick={saveCredentials}
                                    disabled={isSavingCredentials}
                                    className="flex-1 flex items-center justify-center gap-2 px-4 py-3 rounded-lg bg-orange-500 hover:bg-orange-400 text-white font-medium transition-all disabled:opacity-50 disabled:cursor-not-allowed"
                                >
                                    {isSavingCredentials ? (
                                        <RefreshCw className="w-4 h-4 animate-spin" />
                                    ) : (
                                        <Save className="w-4 h-4" />
                                    )}
                                    Sauvegarder
                                </button>

                                <button
                                    onClick={testCredentials}
                                    disabled={isTestingCredentials || !credentials?.configured}
                                    className="flex-1 flex items-center justify-center gap-2 px-4 py-3 rounded-lg bg-sky-500/20 hover:bg-sky-500 text-sky-400 hover:text-white font-medium transition-all border border-sky-500/30 disabled:opacity-50 disabled:cursor-not-allowed"
                                >
                                    {isTestingCredentials ? (
                                        <RefreshCw className="w-4 h-4 animate-spin" />
                                    ) : (
                                        <Zap className="w-4 h-4" />
                                    )}
                                    Tester
                                </button>
                            </div>

                            {/* Help Text */}
                            <div className="p-4 rounded-lg bg-slate-800/50 border border-white/5">
                                <h4 className="text-sm font-medium text-white mb-2">Comment obtenir les credentials ?</h4>
                                <div className="text-xs text-gray-400 space-y-2">
                                    <div>
                                        <span className="text-orange-400 font-medium">Clé Privée:</span>
                                        <ol className="list-decimal list-inside ml-2 mt-1">
                                            <li>Ouvrez MetaMask → Paramètres → Sécurité</li>
                                            <li>Exportez la clé privée de votre wallet Polygon</li>
                                        </ol>
                                    </div>
                                    <div>
                                        <span className="text-purple-400 font-medium">API Credentials:</span>
                                        <ol className="list-decimal list-inside ml-2 mt-1">
                                            <li>Allez sur polymarket.com → Paramètres</li>
                                            <li>Section API → Créer API Key</li>
                                            <li>Copiez API Key, Secret et Passphrase</li>
                                        </ol>
                                    </div>
                                </div>
                            </div>
                        </div>

                        {/* Footer */}
                        <div className="p-6 border-t border-white/10 sticky bottom-0 bg-slate-800/95 backdrop-blur">
                            <button
                                onClick={() => {
                                    setShowCredentialsModal(false);
                                    setCredentialsError(null);
                                    setCredentialsSuccess(null);
                                    setPrivateKeyInput('');
                                    setApiKeyInput('');
                                    setApiSecretInput('');
                                    setPassphraseInput('');
                                }}
                                className="w-full px-4 py-2 rounded-lg text-gray-400 hover:text-white hover:bg-white/5 transition-colors"
                            >
                                Fermer
                            </button>
                        </div>
                    </div>
                </div>
            )}

            {/* Settings Modal */}
            {showSettings && settings && (
                <div className="fixed inset-0 bg-black/60 backdrop-blur-sm z-50 flex items-center justify-center p-4">
                    <div className="bg-gradient-to-br from-slate-900 to-slate-800 rounded-2xl w-full max-w-2xl border border-white/10 shadow-2xl overflow-y-auto max-h-[90vh]">
                        {/* Header */}
                        <div className="flex items-center justify-between p-6 border-b border-white/10">
                            <div className="flex items-center gap-3">
                                <div className="w-10 h-10 rounded-xl bg-emerald-500/20 flex items-center justify-center">
                                    <Settings className="w-5 h-5 text-emerald-400" />
                                </div>
                                <div>
                                    <h2 className="text-xl font-bold text-white">Configuration Bot</h2>
                                    <p className="text-sm text-gray-400">Paramètres de trading automatique</p>
                                </div>
                            </div>
                            <button
                                onClick={() => setShowSettings(false)}
                                className="p-2 rounded-lg hover:bg-white/10 transition-colors"
                            >
                                <X className="w-5 h-5 text-gray-400" />
                            </button>
                        </div>

                        {/* Content */}
                        <div className="p-6 space-y-6">
                            {/* Global Settings */}
                            <div className="space-y-4">
                                <h3 className="text-sm font-semibold text-sky-400 uppercase tracking-wider">
                                    ⚙️ Paramètres Globaux
                                </h3>

                                {/* Mode Selection */}
                                <div>
                                    <label className="text-xs text-gray-400 block mb-1">Mode de Trading</label>
                                    <select
                                        value={settings.bot.mode}
                                        onChange={(e) => setSettings({
                                            ...settings,
                                            bot: { ...settings.bot, mode: e.target.value }
                                        })}
                                        className="w-full bg-slate-800 border border-white/10 rounded-lg p-2 text-white"
                                    >
                                        <option value="PAUSED">Pause - Pas de trading</option>
                                        <option value="SEMI_AUTO">Semi-Auto - Approbation manuelle</option>
                                        <option value="FULL_AUTO">Full Auto - Trading automatique</option>
                                    </select>
                                </div>

                                <div className="grid grid-cols-2 gap-4">
                                    <div>
                                        <label className="text-xs text-gray-400 block mb-1">Capital Total (USDC)</label>
                                        <input
                                            type="number"
                                            value={settings.bot.total_capital}
                                            onChange={(e) => setSettings({
                                                ...settings,
                                                bot: { ...settings.bot, total_capital: Number(e.target.value) }
                                            })}
                                            className="w-full bg-slate-800 border border-white/10 rounded-lg p-2 text-white"
                                        />
                                    </div>
                                    <div>
                                        <label className="text-xs text-gray-400 block mb-1">Max Perte Jour (%)</label>
                                        <input
                                            type="number"
                                            value={settings.bot.max_daily_loss_pct}
                                            onChange={(e) => setSettings({
                                                ...settings,
                                                bot: { ...settings.bot, max_daily_loss_pct: Number(e.target.value) }
                                            })}
                                            className="w-full bg-slate-800 border border-white/10 rounded-lg p-2 text-white"
                                        />
                                    </div>
                                    <div>
                                        <label className="text-xs text-gray-400 block mb-1">Max Positions</label>
                                        <input
                                            type="number"
                                            value={settings.bot.max_positions}
                                            onChange={(e) => setSettings({
                                                ...settings,
                                                bot: { ...settings.bot, max_positions: Number(e.target.value) }
                                            })}
                                            className="w-full bg-slate-800 border border-white/10 rounded-lg p-2 text-white"
                                        />
                                    </div>
                                    <div>
                                        <label className="text-xs text-gray-400 block mb-1">Max Exposition (%)</label>
                                        <input
                                            type="number"
                                            value={settings.bot.max_exposure_pct}
                                            onChange={(e) => setSettings({
                                                ...settings,
                                                bot: { ...settings.bot, max_exposure_pct: Number(e.target.value) }
                                            })}
                                            className="w-full bg-slate-800 border border-white/10 rounded-lg p-2 text-white"
                                        />
                                    </div>
                                </div>
                            </div>

                            {/* Strategy Configs */}
                            <div className="space-y-4">
                                <h3 className="text-sm font-semibold text-emerald-400 uppercase tracking-wider">
                                    📊 Stratégies ({ALL_STRATEGIES.length})
                                </h3>

                                <div className="space-y-3">
                                    {ALL_STRATEGIES.map((strategyName) => (
                                        <StrategyConfigCard
                                            key={strategyName}
                                            name={strategyName}
                                            config={settings.strategies[strategyName] || {
                                                enabled: false,
                                                capital_allocated: 0,
                                                filters: {},
                                                position_sizing: {},
                                                exit_rules: {},
                                                limits: {}
                                            }}
                                            onChange={(newConfig) => setSettings({
                                                ...settings,
                                                strategies: {
                                                    ...settings.strategies,
                                                    [strategyName]: newConfig
                                                }
                                            })}
                                        />
                                    ))}
                                </div>
                            </div>
                        </div>

                        {/* Footer */}
                        <div className="p-6 border-t border-white/10 flex justify-between sticky bottom-0 bg-slate-800/95 backdrop-blur">
                            <button
                                onClick={() => setShowSettings(false)}
                                className="px-4 py-2 rounded-lg text-gray-400 hover:text-white hover:bg-white/5 transition-colors"
                            >
                                Annuler
                            </button>
                            <button
                                onClick={saveSettings}
                                className="flex items-center gap-2 px-6 py-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-white font-medium shadow-lg shadow-emerald-500/20 transition-all"
                            >
                                <Save className="w-4 h-4" />
                                Sauvegarder
                            </button>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}
