from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from vendor_intelligence.storage.database import Base


class Conversation(Base):
    __tablename__ = "chat_conversations"
    __table_args__ = (Index("ix_chat_owner_created", "owner_id", "created_at", "id"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID]
    title: Mapped[str] = mapped_column(Text)
    messages: Mapped[list[dict[str, str]]] = mapped_column(JSONB, default=list)
    intake: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChatRun(Base):
    __tablename__ = "chat_runs"
    __table_args__ = (
        UniqueConstraint("owner_id", "request_id", name="uq_chat_owner_request"),
        CheckConstraint(
            "status IN ('running','completed','failed','cancelled')", name="chat_status"
        ),
        Index(
            "uq_chat_active",
            "conversation_id",
            unique=True,
            postgresql_where=text("status = 'running'"),
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID]
    request_id: Mapped[UUID]
    conversation_id: Mapped[UUID] = mapped_column(ForeignKey("chat_conversations.id"))
    user_input: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="running")
    routing: Mapped[dict[str, str | int]] = mapped_column(JSONB)
    reply: Mapped[str | None] = mapped_column(Text)
    response_state: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    report: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    steps: Mapped[list[dict[str, object]]] = mapped_column(JSONB, default=list)
    usage: Mapped[dict[str, int]] = mapped_column(JSONB, default=dict)
    error_code: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChatActivity(Base):
    __tablename__ = "chat_activity"
    __table_args__ = (
        CheckConstraint(
            "event_type IN ('run.started','run.completed','run.failed','run.cancelled')",
            name="chat_activity_type",
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    actor_id: Mapped[UUID]
    run_id: Mapped[UUID] = mapped_column(ForeignKey("chat_runs.id"))
    event_type: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
