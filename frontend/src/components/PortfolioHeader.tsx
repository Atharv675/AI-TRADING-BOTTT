/**
 * components/PortfolioHeader.tsx
 * ────────────────────────────────
 * Top bar: total equity, daily PnL, weekly PnL, live status dot
 */
'use client';
import { useTradingStore } from '@/lib/store';

export function PortfolioHeader() {
    const { liveData } = useTradingStore();
    const cap = liveData.capital;
    const risk = liveData.risk;
    const ctrl = liveData.control;
    const stats = liveData.rolling_stats;

    const alive = ctrl?.trading_enabled && !ctrl?.emergency_killed;
    const statusLabel = ctrl?.emergency_killed
        ? 'KILLED'
        : ctrl?.manually_paused
            ? 'PAUSED'
            : ctrl?.trading_enabled
                ? 'LIVE'
                : 'INACTIVE';

    return (
        <header style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '1rem 1.5rem',
            background: 'var(--bg-card)',
            borderBottom: '1px solid var(--border)',
            flexWrap: 'wrap',
            gap: '1rem',
        }}>
            {/* Branding */}
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <div className={`live-dot ${alive ? '' : 'dead-dot'}`} />
                <span style={{ fontWeight: 700, fontSize: 16, letterSpacing: '-0.01em' }}>
                    AI Trading
                </span>
                <span className={`badge ${alive ? 'badge-green' : ctrl?.emergency_killed ? 'badge-red' : 'badge-amber'}`}>
                    {statusLabel}
                </span>
            </div>

            {/* Stats row */}
            <div style={{ display: 'flex', gap: '2rem', flexWrap: 'wrap' }}>
                <StatItem label="Total Equity" value={cap ? `$${cap.total.toLocaleString('en', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : '—'} />
                <StatItem label="Active Capital" value={cap ? `$${cap.active_capital.toLocaleString('en', { minimumFractionDigits: 2 })}` : '—'} />
                <StatItem label="Drawdown" value={risk ? `${(risk.current_drawdown_pct * 100).toFixed(2)}%` : '—'} color={risk && risk.current_drawdown_pct > 0.08 ? 'var(--accent-red)' : 'var(--accent-green)'} />
                <StatItem label="Win Rate" value={stats ? `${stats.win_rate_pct.toFixed(1)}%` : '—'} />
                <StatItem label="Expectancy" value={stats ? `${stats.expectancy > 0 ? '+' : ''}${stats.expectancy.toFixed(2)}R` : '—'} color={stats && stats.expectancy > 0 ? 'var(--accent-green)' : 'var(--accent-red)'} />
                <StatItem label="Profit Factor" value={stats ? stats.profit_factor.toFixed(2) : '—'} />
            </div>

            {/* Session info */}
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                <span className="text-muted" style={{ fontSize: 11 }}>
                    {liveData.session ? `UTC ${String(liveData.session.current_utc_hour).padStart(2, '0')}:00` : ''}
                </span>
                <span className={`badge ${liveData.session?.global_window_open ? 'badge-green' : 'badge-gray'}`}>
                    {liveData.session?.global_window_open ? 'Session Open' : 'Session Closed'}
                </span>
            </div>
        </header>
    );
}

function StatItem({ label, value, color }: { label: string; value: string; color?: string }) {
    return (
        <div style={{ textAlign: 'center' }}>
            <div className="stat-label">{label}</div>
            <div className="mono" style={{ fontSize: '1rem', fontWeight: 700, color: color ?? 'var(--text-primary)' }}>
                {value}
            </div>
        </div>
    );
}
