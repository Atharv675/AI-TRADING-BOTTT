/**
 * components/ControlPanel.tsx
 * ────────────────────────────
 * Operational control buttons:
 *   Soft Pause | Resume | Close All & Pause | KILL SWITCH
 * With confirmation dialog for destructive actions.
 */
'use client';
import { useState } from 'react';
import { useTradingStore } from '@/lib/store';
import { control as controlApi } from '@/lib/api';

export function ControlPanel() {
    const ctrl = useTradingStore((s) => s.liveData.control);
    const [busy, setBusy] = useState<string | null>(null);
    const [killConfirm, setKillConfirm] = useState(false);
    const [msg, setMsg] = useState('');

    const act = async (key: string, fn: () => Promise<any>) => {
        setBusy(key);
        setMsg('');
        try {
            const r = await fn();
            setMsg(r.message ?? r.status ?? 'Done');
        } catch (e: any) {
            setMsg(`Error: ${e.message}`);
        } finally {
            setBusy(null);
        }
    };

    const paused = !ctrl?.trading_enabled;
    const killed = ctrl?.emergency_killed;

    return (
        <div className={`card ${killed ? 'glow-red' : ''}`}>
            <div className="section-header">
                <span className="section-title">Operations</span>
                <span className={`badge ${killed ? 'badge-red' : paused ? 'badge-amber' : 'badge-green'}`}>
                    {killed ? 'KILLED' : paused ? 'PAUSED' : 'ACTIVE'}
                </span>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginBottom: 12 }}>
                <button className="btn btn-pause" disabled={paused || !!busy}
                    onClick={() => act('pause', controlApi.softPause)}>
                    {busy === 'pause' ? '…' : '⏸ Soft Pause'}
                </button>

                <button className="btn btn-resume" disabled={!paused || killed || !!busy}
                    onClick={() => act('resume', controlApi.resume)}>
                    {busy === 'resume' ? '…' : '▶ Resume'}
                </button>

                <button className="btn btn-danger" disabled={!!busy}
                    onClick={() => act('closeAll', controlApi.closeAllPause)}
                    style={{ gridColumn: 'span 2' }}>
                    {busy === 'closeAll' ? '…' : '🛑 Close All & Pause'}
                </button>
            </div>

            {/* Kill Switch — requires double confirm */}
            {!killConfirm ? (
                <button className="btn btn-kill" style={{ width: '100%' }}
                    disabled={!!busy} onClick={() => setKillConfirm(true)}>
                    ⚡ EMERGENCY KILL
                </button>
            ) : (
                <div style={{
                    background: 'rgba(239,68,68,0.12)', border: '1px solid rgba(239,68,68,0.4)',
                    borderRadius: 8, padding: '0.75rem', textAlign: 'center'
                }}>
                    <div style={{ color: 'var(--accent-red)', fontWeight: 700, marginBottom: 8 }}>
                        Confirm Emergency Kill?
                    </div>
                    <div style={{ display: 'flex', gap: 10 }}>
                        <button className="btn btn-kill" style={{ flex: 1 }} disabled={!!busy}
                            onClick={() => { setKillConfirm(false); act('kill', controlApi.kill); }}>
                            {busy === 'kill' ? '…' : 'YES — KILL NOW'}
                        </button>
                        <button className="btn btn-ghost" style={{ flex: 1 }} onClick={() => setKillConfirm(false)}>
                            Cancel
                        </button>
                    </div>
                </div>
            )}

            {/* Reactivate (post-kill) */}
            {killed && (
                <button className="btn btn-resume" style={{ width: '100%', marginTop: 10 }}
                    onClick={() => act('reactivate', controlApi.reactivate)} disabled={!!busy}>
                    {busy === 'reactivate' ? '…' : '🔓 Manual Reactivate'}
                </button>
            )}

            {msg && (
                <div style={{ marginTop: 10, fontSize: 12, color: msg.startsWith('Error') ? 'var(--accent-red)' : 'var(--accent-green)' }}>
                    {msg}
                </div>
            )}
        </div>
    );
}
