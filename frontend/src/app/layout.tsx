/**
 * app/layout.tsx — Root Next.js layout
 */
import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
    title: 'AI Trading Dashboard',
    description: 'Production-grade rule-based adaptive trading system monitor',
    robots: 'noindex, nofollow',  // Never indexed — internal tool
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
    return (
        <html lang="en">
            <head>
                <meta name="viewport" content="width=device-width, initial-scale=1" />
            </head>
            <body style={{ minHeight: '100vh', background: 'var(--bg-base)' }}>
                {children}
            </body>
        </html>
    );
}
