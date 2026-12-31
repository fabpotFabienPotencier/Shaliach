"""Voice call log and WebRTC/Meta Calling session model."""

import uuid
from datetime import datetime
from sqlalchemy import String, Integer, Text, DateTime, ForeignKey, Index, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base


class CallRecord(Base):
    __tablename__ = "call_records"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    lead_id: Mapped[str | None] = mapped_column(String, ForeignKey("leads.id", ondelete="SET NULL"), nullable=True)
    conversation_id: Mapped[str | None] = mapped_column(String, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True)
    meta_call_id: Mapped[str | None] = mapped_column(String, unique=True, nullable=True)
    phone_number_id: Mapped[str | None] = mapped_column(String, nullable=True)
    from_number: Mapped[str | None] = mapped_column(String, nullable=True)
    to_number: Mapped[str | None] = mapped_column(String, nullable=True)
    direction: Mapped[str] = mapped_column(String, nullable=False, server_default="INBOUND")
    status: Mapped[str] = mapped_column(String, nullable=False, server_default="RINGING")
    handler_type: Mapped[str] = mapped_column(String, nullable=False, server_default="HUMAN")
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    recording_r2_key: Mapped[str | None] = mapped_column(String, nullable=True)
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    operator_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    sdp_offer: Mapped[str | None] = mapped_column(Text, nullable=True)
    sdp_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    livekit_room_name: Mapped[str | None] = mapped_column(String, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    lead = relationship("Lead", lazy="selectin")

    __table_args__ = (
        Index("ix_call_records_lead_id", "lead_id"),
        Index("ix_call_records_status", "status"),
        Index("ix_call_records_created_at", "created_at"),
    )
