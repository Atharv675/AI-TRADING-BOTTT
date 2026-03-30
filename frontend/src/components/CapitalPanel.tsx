/**
 * components/CapitalPanel.tsx
 * ────────────────────────────
 * Capital bucket display + risk slider control.
 */
'use client';
import { useState } from 'react';
import { useTradingStore } from '@/lib/store';
import { capital as capitalApi } from '@/lib/api';

export function CapitalPanel() {
    const { liveData } = useTradingStore();
    const cap = liveData.capital;
    const slider = liveData.slider;
    const [sliderVal, setSliderVal] = useState(1.0);
    const [busy, setBusy] = useState(false);

    const handleSlider = async (e: React.ChangeEvent<HTMLInputElement>) => {
        const v = parseFloat(e.target.value);
        setSliderVal(v);
    };

    const applySlider = async () => {
        setBusy(true);
        try { await capitalApi.setSlider(sliderVal); }
        catch (err: any) { alert(err.message); }
        finally { setBusy(false); }
    };

    const sliderPct = slider
        ? `${((slider.multiplier - 0.25) / (1.5 - 0.25)) * 100}%`
        : '50%';

    return (
        <div className="card">
            <div className="section-header">
                <span className="section-title">Capital</span>
                {cap && (
                    <span className="mono text-muted" style={{ fontSize: 12 }}>
                        Total: ${cap.total.toLocaleString('en', { minimumFractionDigits: 2 })}
                    </span>
                )}
            </div>

            {/* Buckets */}
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '0.75rem', marginBottom: '1.25rem' }}>
                <Bucket label="Active" value={cap?.active_capital} color="var(--accent-blue)" />
                <Bucket label="Reserve" value={cap?.locked_reserve} color="var(--accent-amber)" />
                <Bucket label="Profits" value={cap?.profit_holding} color="var(--accent-green)" />
            </div>

            {/* Risk Slider */}
            <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                    <span className="stat-label">Risk Multiplier</span>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                        {slider?.locked && (
                            <span className="badge badge-red" title={slider.lock_reason}>🔒 Locked</span>
                        )}
                        <span className="mono" style={{ fontSize: '1.1rem', fontWeight: 700, color: 'var(--accent-blue)' }}>
                            {slider ? `${slider.effective.toFixed(2)}×` : `${sliderVal.toFixed(2)}×`}
                        </span>
                    </div>
                </div>
                <input
                    type="range" min="0.25" max="1.5" step="0.05"
                    value={slider?.multiplier ?? sliderVal}
                    onChange={handleSlider}
                    disabled={slider?.locked || busy}
                    className="risk-slider"
                    style={{ '--pct': sliderPct } as any}
                />
                <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 4 }}>
                    <span className="text-dim" style={{ fontSize: 10 }}>0.25×</span>
                    <span className="text-dim" style={{ fontSize: 10 }}>1.5×</span>
                </div>
                <div style={{ marginTop: 10, display: 'flex', justifyContent: 'flex-end' }}>
                    <button className="btn btn-primary" style={{ fontSize: 12, padding: '6px 14px' }}
                        onClick={applySlider} disabled={slider?.locked || busy}>
                        Apply
                    </button>
                </div>
            </div>
        </div>
    );
}

function Bucket({ label, value, color }: { label: string; value?: number; color: string }) {
    return (
        <div style={{ background: 'var(--bg-card-2)', borderRadius: 8, padding: '0.75rem', borderLeft: `3px solid ${color}` }}>
            <div className="stat-label">{label}</div>
            <div className="mono" style={{ fontSize: '1rem', fontWeight: 700, color }}>
                {value !== undefined ? `$${value.toLocaleString('en', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}` : '—'}
            </div>
        </div>
    );
}
