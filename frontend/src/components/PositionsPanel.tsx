/**
 * components/PositionsPanel.tsx
 * ──────────────────────────────
 * Live open positions table with symbol, side, entry, SL, TP, risk:reward, duration.
 */
'use client';
import { useTradingStore } from '@/lib/store';

export function PositionsPanel() {
    const positions = useTradingStore((s) => s.liveData.positions) ?? [];

    return (
        <div className="card" style={{ overflow: 'hidden' }}>
            <div className="section-header">
                <span className="section-title">Open Positions</span>
                <span className="badge badge-blue">{positions.length} open</span>
            </div>

            {positions.length === 0 ? (
                <div style={{ textAlign: 'center', padding: '2rem', color: 'var(--text-muted)' }}>
                    No open positions
                </div>
            ) : (
                <div style={{ overflowX: 'auto' }}>
                    <table className="data-table">
                        <thead>
                            <tr>
                                <th>Symbol</th>
                                <th>Side</th>
                                <th>Strategy</th>
                                <th>Entry</th>
                                <th>SL</th>
                                <th>TP</th>
                                <th>R:R</th>
                                <th>Open</th>
                            </tr>
                        </thead>
                        <tbody>
                            {positions.map((p: any) => (
                                <tr key={p.order_id}>
                                    <td><span className="mono" style={{ fontWeight: 600 }}>{p.symbol}</span></td>
                                    <td>
                                        <span className={`badge ${p.side === 'buy' ? 'badge-green' : 'badge-red'}`}>
                                            {p.side.toUpperCase()}
                                        </span>
                                    </td>
                                    <td><span className="text-muted">{p.strategy}</span></td>
                                    <td className="mono">{p.entry.toFixed(4)}</td>
                                    <td className="mono text-red">{p.stop_loss.toFixed(4)}</td>
                                    <td className="mono text-green">{p.take_profit.toFixed(4)}</td>
                                    <td className="mono">{p.rr.toFixed(2)}R</td>
                                    <td className="text-muted">{p.open_hours.toFixed(1)}h</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
        </div>
    );
}
