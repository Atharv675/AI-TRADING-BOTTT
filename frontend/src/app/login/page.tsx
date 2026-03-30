/**
 * app/login/page.tsx
 * ───────────────────
 * Two-step login: username+password → then TOTP 2FA code.
 * JWT stored in Zustand (in-memory only — never localStorage).
 */
'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { auth, setToken } from '@/lib/api';
import { useTradingStore } from '@/lib/store';

export default function LoginPage() {
    const router = useRouter();
    const setStoreToken = useTradingStore((s) => s.setToken);

    const [step, setStep] = useState<'creds' | '2fa'>('creds');
    const [username, setUsername] = useState('');
    const [password, setPassword] = useState('');
    const [totp, setTotp] = useState('');
    const [preAuthToken, setPreAuthToken] = useState('');
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);

    const handleLogin = async (e: React.FormEvent) => {
        e.preventDefault();
        setError('');
        setLoading(true);
        try {
            const res = await auth.login(username, password);
            setPreAuthToken(res.pre_auth_token);
            setStep('2fa');
        } catch (err: any) {
            setError(err.message ?? 'Login failed');
        } finally {
            setLoading(false);
        }
    };

    const handle2FA = async (e: React.FormEvent) => {
        e.preventDefault();
        setError('');
        setLoading(true);
        try {
            const res = await auth.verify2fa(preAuthToken, totp);
            setToken(res.access_token);
            setStoreToken(res.access_token);
            router.push('/');
        } catch (err: any) {
            setError(err.message ?? '2FA verification failed');
        } finally {
            setLoading(false);
        }
    };

    return (
        <div style={{
            minHeight: '100vh',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            background: 'radial-gradient(ellipse at 20% 50%, rgba(79,142,247,0.07) 0%, transparent 60%), var(--bg-base)',
        }}>
            {/* Decorative grid lines */}
            <div style={{
                position: 'fixed', inset: 0, pointerEvents: 'none',
                backgroundImage: 'linear-gradient(rgba(99,120,196,0.04) 1px, transparent 1px), linear-gradient(90deg, rgba(99,120,196,0.04) 1px, transparent 1px)',
                backgroundSize: '48px 48px',
            }} />

            <div className="card fade-in" style={{ width: '100%', maxWidth: 400, padding: '2rem', position: 'relative' }}>
                {/* Header */}
                <div style={{ textAlign: 'center', marginBottom: '2rem' }}>
                    <div style={{
                        width: 56, height: 56, borderRadius: '50%', margin: '0 auto 1rem',
                        background: 'linear-gradient(135deg, #4f8ef7, #a855f7)',
                        display: 'flex', alignItems: 'center', justifyContent: 'center',
                        fontSize: 24, boxShadow: '0 0 32px rgba(79,142,247,0.4)',
                    }}>⚡</div>
                    <h1 style={{ fontSize: '1.4rem', fontWeight: 700, marginBottom: 6 }}>AI Trading</h1>
                    <p className="text-muted" style={{ fontSize: 13 }}>
                        {step === 'creds' ? 'Sign in to your account' : 'Enter your 2FA code'}
                    </p>
                </div>

                {/* Step indicator */}
                <div style={{ display: 'flex', gap: 8, marginBottom: '1.5rem' }}>
                    {(['creds', '2fa'] as const).map((s, i) => (
                        <div key={s} style={{
                            flex: 1, height: 3, borderRadius: 2,
                            background: step === s || (i === 0 && step === '2fa')
                                ? 'var(--accent-blue)' : 'var(--border)',
                        }} />
                    ))}
                </div>

                {step === 'creds' ? (
                    <form onSubmit={handleLogin}>
                        <div style={{ marginBottom: '1rem' }}>
                            <label className="stat-label" style={{ display: 'block', marginBottom: 6 }}>Username</label>
                            <input
                                type="text" autoComplete="username" required
                                value={username} onChange={(e) => setUsername(e.target.value)}
                                style={inputStyle}
                                placeholder="admin"
                            />
                        </div>
                        <div style={{ marginBottom: '1.5rem' }}>
                            <label className="stat-label" style={{ display: 'block', marginBottom: 6 }}>Password</label>
                            <input
                                type="password" autoComplete="current-password" required
                                value={password} onChange={(e) => setPassword(e.target.value)}
                                style={inputStyle}
                                placeholder="••••••••"
                            />
                        </div>
                        {error && <div style={{ color: 'var(--accent-red)', fontSize: 13, marginBottom: 12 }}>{error}</div>}
                        <button type="submit" className="btn btn-primary" style={{ width: '100%', justifyContent: 'center', height: 42 }} disabled={loading}>
                            {loading ? 'Signing in…' : 'Continue →'}
                        </button>
                    </form>
                ) : (
                    <form onSubmit={handle2FA}>
                        <div style={{ marginBottom: '1.5rem', textAlign: 'center' }}>
                            <label className="stat-label" style={{ display: 'block', marginBottom: 12 }}>6-Digit TOTP Code</label>
                            <input
                                type="text" inputMode="numeric" pattern="\d{6}" maxLength={6} required
                                value={totp} onChange={(e) => setTotp(e.target.value.replace(/\D/, ''))}
                                style={{ ...inputStyle, textAlign: 'center', fontSize: '1.8rem', letterSpacing: '0.4em', fontFamily: 'var(--font-mono)', height: 64 }}
                                placeholder="000000"
                                autoFocus
                            />
                        </div>
                        {error && <div style={{ color: 'var(--accent-red)', fontSize: 13, marginBottom: 12 }}>{error}</div>}
                        <button type="submit" className="btn btn-primary" style={{ width: '100%', justifyContent: 'center', height: 42 }} disabled={loading || totp.length !== 6}>
                            {loading ? 'Verifying…' : '✓ Verify & Enter'}
                        </button>
                        <button type="button" className="btn btn-ghost" style={{ width: '100%', justifyContent: 'center', marginTop: 8 }}
                            onClick={() => { setStep('creds'); setError(''); setTotp(''); }}>
                            ← Back
                        </button>
                    </form>
                )}

                <div style={{ marginTop: '1.5rem', textAlign: 'center' }}>
                    <span className="text-dim" style={{ fontSize: 11 }}>
                        OWASP compliant · Trade-only API · Testnet safe
                    </span>
                </div>
            </div>
        </div>
    );
}

const inputStyle: React.CSSProperties = {
    display: 'block',
    width: '100%',
    background: 'var(--bg-card-2)',
    border: '1px solid var(--border)',
    borderRadius: 8,
    padding: '10px 14px',
    color: 'var(--text-primary)',
    fontSize: 14,
    outline: 'none',
    transition: 'border-color 0.15s',
};
