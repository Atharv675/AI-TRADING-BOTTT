/**
 * components/StrategyPerfPanel.tsx
 * ─────────────────────────────────
 * Per-strategy rolling performance with allocation fraction bar.
 */
'use client';
import { useTradingStore } from '@/lib/store';

export function StrategyPerfPanel() {
    const trades = useTradingStore((s) => s.liveData.recent_trades) ?? [];

    // Derive per-strategy stats from recent_trades in the WS payload
    const byStrategy: Record<string, { count: number; r: number[]; pnl: number[] }> = {};
    for (const t of trades) {
        if (!byStrategy[t.strategy]) byStrategy[t.strategy] = { count: 0, r: [], pnl: [] };
        byStrategy[t.strategy].count++;
        byStrategy[t.strategy].r.push(t.r);
        byStrategy[t.strategy].pnl.push(t.pnl);
    }

    const rows = Object.entries(byStrategy).map(([name, d]) => {
        const expectancy = d.r.length ? d.r.reduce((a, b) => a + b, 0) / d.r.length : 0;
        const wins = d.pnl.filter(p => p > 0).reduce((a, b) => a + b, 0);
        const losses = Math.abs(d.pnl.filter(p => p < 0).reduce((a, b) => a + b, 0));
        return { name, count: d.count, expectancy, profitFactor: losses ? wins / losses : 0 };
    });

    return (
        <div className="card">
            <div className="section-header">
                <span className="section-title">Strategy Performance</span>
                <span className="badge badge-blue">{rows.length} active</span>
            </div>

            {rows.length === 0 ? (
                <div style={{ textAlign: 'center', padding: '1.5rem', color: 'var(--text-muted)' }}>No trade data yet</div>
            ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {rows.map((r) => (
                        <div key={r.name} style={{ background: 'var(--bg-card-2)', borderRadius: 8, padding: '0.75rem' }}>
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                                <span style={{ fontWeight: 600, fontSize: 13 }}>{r.name}</span>
                                <div style={{ display: 'flex', gap: 8 }}>
                                    <span className={`mono ${r.expectancy >= 0 ? 'text-green' : 'text-red'}`} style={{ fontSize: 13, fontWeight: 700 }}>
                                        {r.expectancy >= 0 ? '+' : ''}{r.expectancy.toFixed(2)}R
                                    </span>
                                    <span className="badge badge-gray">PF {r.profitFactor.toFixed(2)}</span>
                                </div>
                            </div>
                            <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
                                <span className="text-muted" style={{ fontSize: 11 }}>{r.count} trades</span>
                                <div className="progress-bar" style={{ flex: 1 }}>
                                    <div className="progress-fill" style={{
                                        width: `${Math.min(r.profitFactor / 3 * 100, 100)}%`,
                                        background: r.expectancy >= 0 ? 'var(--accent-green)' : 'var(--accent-red)'
                                    }} />
                                </div>
                            </div>
                        </div>
                    ))}
                </div>
            )}
        </div>
    );
}
