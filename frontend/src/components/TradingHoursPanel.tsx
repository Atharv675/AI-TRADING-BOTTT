/**
 * components/TradingHoursPanel.tsx
 * ─────────────────────────────────
 * Shows current global trading window + per-session status.
 * Allows operator to update global hours via a simple form.
 */
'use client';
import { useState } from 'react';
import { useTradingStore } from '@/lib/store';
import { config as configApi } from '@/lib/api';

export function TradingHoursPanel() {
    const session = useTradingStore((s) => s.liveData.session);
    const [startH, setStartH] = useState(0);
    const [endH, setEndH] = useState(23);
    const [busy, setBusy] = useState(false);
    const [msg, setMsg] = useState('');

    const save = async () => {
        setBusy(true);
        try {
            await configApi.setTradingHours(startH, endH);
            setMsg('Trading hours updated');
        } catch (e: any) {
            setMsg(`Error: ${e.message}`);
        } finally {
            setBusy(false);
        }
    };

    return (
        <div className="card">
            <div className="section-header">
                <span className="section-title">Trading Hours (UTC)</span>
                <span className={`badge ${session?.global_window_open ? 'badge-green' : 'badge-amber'}`}>
                    {session?.global_window_open ? 'Session Open' : 'Session Closed'}
                </span>
            </div>

            {session && (
                <div style={{
                    marginBottom: '1rem', background: 'var(--bg-card-2)', borderRadius: 8, padding: '0.75rem',
                    display: 'flex', gap: '1.5rem', flexWrap: 'wrap'
                }}>
                    <div>
                        <div className="stat-label">Current UTC Hour</div>
                        <div className="mono" style={{ fontWeight: 700 }}>{String(session.current_utc_hour).padStart(2, '0')}:00</div>
                    </div>
                    <div>
                        <div className="stat-label">Window</div>
                        <div className="mono" style={{ fontWeight: 700 }}>
                            {String(session.global_start_utc).padStart(2, '0')}:00 – {String(session.global_end_utc).padStart(2, '0')}:00
                        </div>
                    </div>
                </div>
            )}

            <div style={{ display: 'flex', gap: 8, alignItems: 'flex-end', flexWrap: 'wrap' }}>
                <div>
                    <label className="stat-label" style={{ display: 'block', marginBottom: 4 }}>Start Hour UTC</label>
                    <input type="number" min={0} max={23} value={startH}
                        onChange={(e) => setStartH(parseInt(e.target.value))}
                        style={{
                            width: 70, background: 'var(--bg-card-2)', border: '1px solid var(--border)',
                            borderRadius: 6, padding: '6px 10px', color: 'var(--text-primary)',
                            fontFamily: 'var(--font-mono)', fontSize: 14
                        }}
                    />
                </div>
                <div>
                    <label className="stat-label" style={{ display: 'block', marginBottom: 4 }}>End Hour UTC</label>
                    <input type="number" min={0} max={23} value={endH}
                        onChange={(e) => setEndH(parseInt(e.target.value))}
                        style={{
                            width: 70, background: 'var(--bg-card-2)', border: '1px solid var(--border)',
                            borderRadius: 6, padding: '6px 10px', color: 'var(--text-primary)',
                            fontFamily: 'var(--font-mono)', fontSize: 14
                        }}
                    />
                </div>
                <button className="btn btn-primary" onClick={save} disabled={busy} style={{ height: 36 }}>
                    {busy ? '…' : 'Save'}
                </button>
            </div>
            {msg && <div style={{
                marginTop: 8, fontSize: 12,
                color: msg.startsWith('Error') ? 'var(--accent-red)' : 'var(--accent-green)'
            }}>{msg}</div>}
        </div>
    );
}
