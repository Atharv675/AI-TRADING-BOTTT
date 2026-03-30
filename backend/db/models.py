"""
db/models.py
─────────────
SQLAlchemy ORM models for persistent storage.

Design decisions
─────────────────
• All queries use the ORM parameterized interface — no raw SQL strings.
• SQL injection is prevented by default (OWASP A03).
• Timestamps are always UTC-aware.
• Sensitive fields (API key name, not value) stored as VARCHAR — never secrets.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    DECIMAL,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Trade(Base):
    """
    Completed trade record.
    Populated after every position close by the performance tracker.
    """

    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    strategy: Mapped[str] = mapped_column(String(64), nullable=False)
    regime: Mapped[str] = mapped_column(String(32), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    side: Mapped[str] = mapped_column(String(8), nullable=False)

    entry_price: Mapped[float] = mapped_column(DECIMAL(20, 8), nullable=False)
    exit_price: Mapped[float] = mapped_column(DECIMAL(20, 8), nullable=False)
    qty: Mapped[float] = mapped_column(DECIMAL(20, 8), nullable=False)
    stop_loss: Mapped[float] = mapped_column(DECIMAL(20, 8), nullable=False)
    take_profit: Mapped[float] = mapped_column(DECIMAL(20, 8), nullable=False)

    pnl_usdt: Mapped[float] = mapped_column(DECIMAL(20, 8), nullable=False)
    r_multiple: Mapped[float] = mapped_column(Float, nullable=False)
    mfe: Mapped[float] = mapped_column(Float, nullable=True)    # Max Favourable Excursion
    mae: Mapped[float] = mapped_column(Float, nullable=True)    # Max Adverse Excursion
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    slippage_pct: Mapped[float] = mapped_column(Float, nullable=True)

    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CapitalSnapshot(Base):
    """
    Periodic capital state snapshot for historical charting.
    Inserted at configurable intervals (e.g. every hour).
    """

    __tablename__ = "capital_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    active_capital: Mapped[float] = mapped_column(DECIMAL(20, 2), nullable=False)
    locked_reserve: Mapped[float] = mapped_column(DECIMAL(20, 2), nullable=False)
    profit_holding: Mapped[float] = mapped_column(DECIMAL(20, 2), nullable=False)
    total_equity: Mapped[float] = mapped_column(DECIMAL(20, 2), nullable=False)
    drawdown_pct: Mapped[float] = mapped_column(Float, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


class StrategyPerf(Base):
    """
    Periodic rolling performance snapshot per strategy.
    Used to build strategy performance charts.
    """

    __tablename__ = "strategy_perf"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    strategy: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    expectancy: Mapped[float] = mapped_column(Float, nullable=False)
    profit_factor: Mapped[float] = mapped_column(Float, nullable=False)
    win_rate_pct: Mapped[float] = mapped_column(Float, nullable=False)
    trade_count: Mapped[int] = mapped_column(Integer, nullable=False)
    allocation_fraction: Mapped[float] = mapped_column(Float, nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AuditLog(Base):
    """
    Operational audit log — every significant action is recorded here.
    Used for compliance and incident investigation.
    """

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)     # 'system' or username
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    detail: Mapped[str] = mapped_column(Text, nullable=True)
    ip_address: Mapped[str] = mapped_column(String(45), nullable=True)  # IPv6 max 45 chars
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
