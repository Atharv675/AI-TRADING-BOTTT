/**
 * components/RiskPanel.tsx
 * ─────────────────────────
 * Live risk engine snapshot: open risk, daily/weekly loss, drawdown,
 * consecutive losses, circuit breaker warning.
 */
'use client';
import { useTradingStore } from '@/lib/store';

export function RiskPanel() {
    const risk = useTradingStore((s) => s.liveData.risk);

    if (!risk) return <PanelSkeleton title="Risk Status" />;

    const dd = (risk.current_drawdown_pct * 100).toFixed(2);
    const ddPct = Math.min(risk.current_drawdown_pct / 0.12 * 100, 100);
    const dailyLossPct = Math.min(risk.daily_loss_pct / 0.03 * 100, 100);
    const openRiskPct = Math.min(risk.open_risk_pct / 0.04 * 100, 100);

    return (
        <div className={`card ${risk.circuit_breaker_active ? 'glow-red' : ''}`}>
            <div className="section-header">
                <span className="section-title">Risk Status</span>
                {risk.circuit_breaker_active && (
                    <span className="badge badge-red">⚡ Circuit Breaker</span>
                )}
                {!risk.circuit_breaker_active && <span className="badge badge-green">Nominal</span>}
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem' }}>
                <RiskBar label="Open Risk" value={`${(risk.open_risk_pct * 100).toFixed(2)}%`}
                    pct={openRiskPct} limit="4%" color={openRiskPct > 80 ? 'var(--accent-red)' : 'var(--accent-blue)'} />
                <RiskBar label="Daily Loss" value={`${(risk.daily_loss_pct * 100).toFixed(2)}%`}
                    pct={dailyLossPct} limit="3%" color={dailyLossPct > 80 ? 'var(--accent-red)' : 'var(--accent-amber)'} />
                <RiskBar label="Drawdown" value={`${dd}%`}
                    pct={ddPct} limit="12%" color={ddPct > 60 ? 'var(--accent-red)' : 'var(--accent-blue)'} />
                <div>
                    <div className="stat-label">Consecutive Losses</div>
                    <div className="mono" style={{
                        fontSize: '1.4rem', fontWeight: 700,
                        color: risk.consecutive_losses >= 4 ? 'var(--accent-red)' : 'var(--text-primary)'
                    }}>
                        {risk.consecutive_losses} <span className="text-muted" style={{ fontSize: 12 }}>/ 5</span>
                    </div>
                </div>
            </div>

            <div style={{ marginTop: '1rem', display: 'flex', gap: 12, flexWrap: 'wrap' }}>
                <Chip label="Daily Trades" value={`${risk.daily_trades}/8`} warn={risk.daily_trades >= 7} />
                <Chip label="Weekly Loss" value={`${(risk.weekly_loss_pct * 100).toFixed(2)}%`}
                    warn={risk.weekly_loss_pct > 0.04} />
            </div>
        </div>
    );
}

function RiskBar({ label, value, pct, limit, color }: any) {
    return (
        <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                <span className="stat-label">{label}</span>
                <span className="mono text-muted" style={{ fontSize: 11 }}>lim {limit}</span>
            </div>
            <div className="mono" style={{ fontSize: '1.1rem', fontWeight: 700, marginBottom: 6, color }}>{value}</div>
            <div className="progress-bar">
                <div className="progress-fill" style={{ width: `${pct}%`, background: color }} />
            </div>
        </div>
    );
}

function Chip({ label, value, warn }: { label: string; value: string; warn: boolean }) {
    return (
        <div style={{
            background: warn ? 'rgba(239,68,68,0.1)' : 'var(--bg-card-2)',
            border: `1px solid ${warn ? 'rgba(239,68,68,0.3)' : 'var(--border)'}`,
            borderRadius: 8,
            padding: '4px 12px',
        }}>
            <div style={{ fontSize: 10, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.08em' }}>{label}</div>
            <div className="mono" style={{ fontWeight: 700, color: warn ? 'var(--accent-red)' : 'var(--text-primary)' }}>{value}</div>
        </div>
    );
}

function PanelSkeleton({ title }: { title: string }) {
    return (
        <div className="card">
            <div className="section-header"><span className="section-title">{title}</span></div>
            <div style={{ height: 120, background: 'var(--bg-card-2)', borderRadius: 8 }} />
        </div>
    );
}
