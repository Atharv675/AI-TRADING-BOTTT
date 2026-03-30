/**
 * hooks/useWebSocket.ts
 * ──────────────────────
 * Auto-reconnecting WebSocket hook for live dashboard data.
 *
 * - Connects with JWT from memory (never from localStorage).
 * - Parses incoming JSON and dispatches to the Zustand store.
 * - Implements exponential backoff on disconnect.
 * - Sends ping every 20s to keep the connection alive.
 */

'use client';

import { useEffect, useRef } from 'react';
import { useTradingStore } from '@/lib/store';

const WS_URL = process.env.NEXT_PUBLIC_WS_URL ?? 'wss://localhost/ws/dashboard';
const PING_INTERVAL_MS = 20_000;
const BASE_RECONNECT_MS = 1_000;
const MAX_RECONNECT_MS = 30_000;

export function useWebSocket(token: string | null) {
    const setLiveData = useTradingStore((s) => s.setLiveData);
    const wsRef = useRef<WebSocket | null>(null);
    const retryCount = useRef(0);
    const pingTimer = useRef<ReturnType<typeof setInterval> | null>(null);

    useEffect(() => {
        if (!token) return;

        let destroyed = false;

        function connect() {
            if (destroyed) return;

            const url = `${WS_URL}?token=${encodeURIComponent(token!)}`;
            const ws = new WebSocket(url);
            wsRef.current = ws;

            ws.onopen = () => {
                retryCount.current = 0;
                // Start ping loop
                pingTimer.current = setInterval(() => {
                    if (ws.readyState === WebSocket.OPEN) ws.send('ping');
                }, PING_INTERVAL_MS);
            };

            ws.onmessage = (event) => {
                try {
                    const data = JSON.parse(event.data);
                    if (data.type === 'dashboard_update') {
                        setLiveData(data);
                    }
                } catch (_) {/* ignore parse errors */ }
            };

            ws.onerror = () => { /* handled by onclose */ };

            ws.onclose = () => {
                if (pingTimer.current) clearInterval(pingTimer.current);
                if (destroyed) return;
                // Exponential backoff reconnect
                const delay = Math.min(
                    BASE_RECONNECT_MS * 2 ** retryCount.current,
                    MAX_RECONNECT_MS,
                );
                retryCount.current++;
                setTimeout(connect, delay);
            };
        }

        connect();

        return () => {
            destroyed = true;
            if (pingTimer.current) clearInterval(pingTimer.current);
            wsRef.current?.close();
        };
    }, [token, setLiveData]);
}
