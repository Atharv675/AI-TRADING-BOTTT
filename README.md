# AI Trading Dashboard

An institutional-grade algorithmic trading system built for cryptocurrency markets. It features a modern Next.js frontend, a robust FastAPI backend connected directly to Binance, and multiple automated trading strategies governed by strict risk management constraints.

##  Features

*   **Real-time Dashboard:** Monitor portfolio equity, open positions, capital allocation, and current dynamic risk status.
*   **Automated Trading Engines:** Implements institutional market structures like **VWAP Bounce** and **Order Flow Imbalance**.
*   **Regime Engine classification:** Only allows algorithms to trade during their mathematically ideal market conditions (e.g., only trading pullbacks during a confirmed 'Trend' regime).
*   **Dual-layer Risk Management:**
    *   Dynamic position sizing based on Account Equity.
    *   Hard circuit breakers (Max Daily Loss %, Max Consecutive Losses).
*   **Control Panel:** Override algorithms instantly with Soft Pause, Close All & Pause, or use the Emergency Kill Switch to exit the market.

##  Tech Stack

*   **Frontend:** Next.js, React, Tailwind CSS, Recharts (for Equity Curve visualization)
*   **Backend:** Python 3.10+, FastAPI, ccxt (Binance API), Pandas/Numpy (algorithm execution)
*   **Database:** PostgreSQL (historical trades & equity), Redis (live state & rate limiting)
*   **Infrastructure:** Docker Compose, Nginx

##  Quick Start Setup

Ensure you have **Docker Desktop** installed and running on your machine.

1.  **Clone the Repository** and open the project root in your terminal.
2.  **Configure Environment Variables:**
    Open the `.env` file and insert your **Binance Testnet** (or Live) API keys:
    ```ini
    API_KEY="your_binance_api_key_here"
    API_SECRET="your_binance_api_secret_here"
    ```
3.  **Deploy the System:**
    Run the following command to build the containers and launch the system silently in the background:
    ```bash
    docker-compose up --build -d
    ```
4.  **Access the Dashboard:**
    Open your browser and navigate to:
     `http://localhost`
5.  **Login Credentials:**
    *   Username: `admin`
    *   Password: `admin`
    *   *(Note: 2FA requires setting up an Authenticator app using the QR code provisioning link in your backend logs).*

## Configuring Trading Algorithms

You can adjust how aggressively the bot trades by modifying the risk parameters in your `.env` file. To see **higher frequency trading**, loosen the default safety constraints:

```ini
# Example configuration for faster, more frequent algorithmic execution:
MAX_DAILY_LOSS_PCT=0.10             # Allow up to a 10% daily drawdown
MAX_WEEKLY_LOSS_PCT=0.20            # Allow up to a 20% weekly drawdown
MAX_CONSECUTIVE_LOSSES=10           # Allow the bot to endure a longer losing streak
MAX_TRADES_PER_ASSET_PER_DAY=15     # Allow multiple repeat entries on the same asset (e.g. BTC)
MAX_TOTAL_TRADES_PER_DAY=40         # Give the bot freedom across the entire portfolio
```

**Important:** Whenever you change the `.env` file, you must restart the backend for the new rules to take effect:
```bash
docker-compose up -d --build backend
```

##  Trading Hours Configuration

If your dashboard shows the badge **SESSION CLOSED**, the bot is not allowed to trade yet.

To authorize 24/7 trading:
1.  Locate the bottom panel on the Dashboard named **TRADING HOURS (UTC)**.
2.  Set `Start Hour UTC` to `0`
3.  Set `End Hour UTC` to `23` (Always use 23, not 24)
4.  Click **Save**.
The badge will instantly flip to green (**SESSION OPEN**).

##  Viewing Automated Trades

*   **Dashboard Visuals:** When a trade triggers, you will instantly see it populate under the `OPEN POSITIONS` panel. Once it closes, it moves horizontally to the `TRADE LOG` section.
*   **Console Logs:** To peek into the mathematics behind the scenes, or watch the exact moment the Regime Engine authorizes a trade, stream the backend logs:
    ```bash
    docker-compose logs -f backend
    ```
