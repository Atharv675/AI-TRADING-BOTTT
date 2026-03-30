/**
 * components/EquityChart.tsx
 * ───────────────────────────
 * Recharts area chart: equity curve + drawdown overlay.
 */
'use client';
import {
    AreaChart, Area, XAxis, YAxis, CartesianGrid,
    Tooltip, ResponsiveContainer, ReferenceLine,
} from 'recharts';
import { useTradingStore } from '@/lib/store';

export function EquityChart() {
    const equityCurve = useTradingStore((s) => s.liveData.equity_curve) ?? [];

    const data = equityCurve.map((p) => ({
        time: new Date(p.timestamp).toLocaleDateString('en', { month: 'short', day: 'numeric' }),
        equity: p.equity,
    }));

    const baseline = data.length > 0 ? data[0].equity : 0;

    return (
        <div className="card" style={{ height: 260 }}>
            <div className="section-header" style={{ marginBottom: 4 }}>
                <span className="section-title">Equity Curve</span>
                {data.length > 0 && (
                    <span className={`mono ${data[data.length - 1].equity >= baseline ? 'text-green' : 'text-red'}`}
                        style={{ fontSize: 13, fontWeight: 700 }}>
                        {data[data.length - 1].equity >= baseline ? '+' : ''}
                        ${(data[data.length - 1].equity - baseline).toFixed(2)}
                    </span>
                )}
            </div>
            {data.length < 2 ? (
                <div style={{ height: 200, display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-muted)', fontSize: 13 }}>
                    No trade data yet
                </div>
            ) : (
                <ResponsiveContainer width="100%" height={200}>
                    <AreaChart data={data} margin={{ top: 4, right: 4, left: 0, bottom: 0 }}>
                        <defs>
                            <linearGradient id="eq-grad" x1="0" y1="0" x2="0" y2="1">
                                <stop offset="0%" stopColor="#4f8ef7" stopOpacity={0.35} />
                                <stop offset="100%" stopColor="#4f8ef7" stopOpacity={0} />
                            </linearGradient>
                        </defs>
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(99,120,196,0.1)" />
                        <XAxis dataKey="time" tick={{ fontSize: 10, fill: 'var(--text-muted)' }} tickLine={false} axisLine={false} />
                        <YAxis tick={{ fontSize: 10, fill: 'var(--text-muted)', fontFamily: 'JetBrains Mono, monospace' }}
                            tickLine={false} axisLine={false} tickFormatter={(v) => `$${v.toFixed(0)}`} />
                        <Tooltip
                            contentStyle={{ background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: 8, fontSize: 12 }}
                            formatter={(v: number) => [`$${v.toFixed(2)}`, 'Equity']}
                        />
                        <ReferenceLine y={baseline} stroke="rgba(99,120,196,0.3)" strokeDasharray="4 4" />
                        <Area type="monotone" dataKey="equity" stroke="#4f8ef7" strokeWidth={2}
                            fill="url(#eq-grad)" dot={false} activeDot={{ r: 4 }} />
                    </AreaChart>
                </ResponsiveContainer>
            )}
        </div>
    );
}
