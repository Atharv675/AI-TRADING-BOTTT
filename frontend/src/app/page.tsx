/**
 * app/page.tsx — Main Dashboard Page
 * ─────────────────────────────────────
 * Protected route: redirects to /login if no JWT token.
 * WebSocket hook fires on mount and populates Zustand store,
 * which all panels read from via selectors.
 */
'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { useTradingStore } from '@/lib/store';
import { useWebSocket } from '@/hooks/useWebSocket';

import { PortfolioHeader } from '@/components/PortfolioHeader';
import { RiskPanel } from '@/components/RiskPanel';
import { CapitalPanel } from '@/components/CapitalPanel';
import { ControlPanel } from '@/components/ControlPanel';
import { PositionsPanel } from '@/components/PositionsPanel';
import { EquityChart } from '@/components/EquityChart';
import { StrategyPerfPanel } from '@/components/StrategyPerfPanel';
import { TradeLogPanel } from '@/components/TradeLogPanel';
import { TradingHoursPanel } from '@/components/TradingHoursPanel';

export default function DashboardPage() {
    const token = useTradingStore((s) => s.token);
    const router = useRouter();

    // Redirect to login if no token
    useEffect(() => {
        if (!token) router.replace('/login');
    }, [token, router]);

    // Start WebSocket live data feed
    useWebSocket(token);

    if (!token) return null;

    return (
        <div style={{ minHeight: '100vh', display: 'flex', flexDirection: 'column' }}>
            {/* ── Top navigation bar ─────────────────────────────────────── */}
            <PortfolioHeader />

            {/* ── Main dashboard grid ──────────────────────────────────────── */}
            <main style={{ flex: 1, padding: '1.25rem', display: 'flex', flexDirection: 'column', gap: '1rem' }}>

                {/* Row 1: Risk + Capital + Control (3 columns) */}
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '1rem' }}>
                    <RiskPanel />
                    <CapitalPanel />
                    <ControlPanel />
                </div>

                {/* Row 2: Equity Chart (full width) */}
                <EquityChart />

                {/* Row 3: Positions Table (full width) */}
                <PositionsPanel />

                {/* Row 4: Strategy Perf + Trade Log (2 columns) */}
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem' }}>
                    <StrategyPerfPanel />
                    <TradeLogPanel />
                </div>

                {/* Row 5: Trading Hours config */}
                <TradingHoursPanel />

            </main>

            {/* ── Footer ────────────────────────────────────────────────────── */}
            <footer style={{
                padding: '0.75rem 1.5rem',
                borderTop: '1px solid var(--border)',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                fontSize: 11,
                color: 'var(--text-dim)',
            }}>
                <span>AI Trading System v1.0 · Deterministic Rule-Based</span>
                <span>All risk limits enforced server-side · API keys never exposed to dashboard</span>
            </footer>
        </div>
    );
}
