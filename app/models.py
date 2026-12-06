from __future__ import annotations

import datetime as dt
from sqlalchemy import Boolean, DateTime, Integer, JSON, String, Text, UniqueConstraint, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


class Base(DeclarativeBase):
    pass


class UserSession(Base):
    """Persistent multi-tenant user FSM state keyed cleanly by (tenant_id, phone_number)."""
    __tablename__ = "user_sessions"
    __table_args__ = (UniqueConstraint("tenant_id", "phone_number", name="uq_tenant_phone"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    phone_number: Mapped[str] = mapped_column(String(32), index=True)
    current_state: Mapped[str] = mapped_column(String(64), default="ROOT")
    context_data: Mapped[dict] = mapped_column(JSON, default=dict)
    handover_active: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: dt.datetime.now(dt.timezone.utc),
        onupdate=lambda: dt.datetime.now(dt.timezone.utc),
    )


class MessageLog(Base):
    """Audit trail & idempotency record preventing out-of-order/duplicate webhook replays."""
    __tablename__ = "message_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_sid: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    phone_number: Mapped[str] = mapped_column(String(32))
    direction: Mapped[str] = mapped_column(String(16))  # inbound | outbound
    body: Mapped[str] = mapped_column(Text)
    state_at_event: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: dt.datetime.now(dt.timezone.utc),
    )


def create_db_session_factory(database_url: str = "sqlite:///./whatsapp_fsm.db"):
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    engine = create_engine(database_url, connect_args=connect_args, future=True)
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)
