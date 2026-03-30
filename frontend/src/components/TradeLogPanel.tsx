/**
 * components/TradeLogPanel.tsx
 * ─────────────────────────────
 * Recent trades table: symbol, side, strategy, PnL, R multiple, duration.
 */
'use client';
import { useTradingStore } from '@/lib/store';

export function TradeLogPanel() {
    const trades = useTradingStore((s) => s.liveData.recent_trades) ?? [];

    return (
        <div className="card" style={{ overflow: 'hidden' }}>
            <div className="section-header">
                <span className="section-title">Trade Log</span>
                <span className="badge badge-gray">{trades.length} trades</span>
            </div>
            {trades.length === 0 ? (
                <div style={{ textAlign: 'center', padding: '1.5rem', color: 'var(--text-muted)' }}>
                    No completed trades yet
                </div>
            ) : (
                <div style={{ overflowX: 'auto', maxHeight: 300, overflowY: 'auto' }}>
                    <table className="data-table">
                        <thead><tr>
                            <th>Symbol</th><th>Side</th><th>Strategy</th>
                            <th>PnL</th><th>R</th><th>Dur</th>
                        </tr></thead>
                        <tbody>
                            {[...trades].reverse().map((t: any) => (
                                <tr key={t.trade_id}>
                                    <td className="mono" style={{ fontWeight: 600 }}>{t.symbol}</td>
                                    <td><span className={`badge ${t.side === 'buy' ? 'badge-green' : 'badge-red'}`}>{t.side.toUpperCase()}</span></td>
                                    <td className="text-muted">{t.strategy}</td>
                                    <td className={`mono ${t.pnl >= 0 ? 'text-green' : 'text-red'}`} style={{ fontWeight: 700 }}>
                                        {t.pnl >= 0 ? '+' : ''}${t.pnl.toFixed(2)}
                                    </td>
                                    <td className={`mono ${t.r >= 0 ? 'text-green' : 'text-red'}`}>
                                        {t.r >= 0 ? '+' : ''}{t.r.toFixed(2)}R
                                    </td>
                                    <td className="text-muted">{t.duration_min}m</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
        </div>
    );
}
