"""Channel opt-in consent and Meta calling permission tracking model."""

import uuid
from datetime import datetime
from sqlalchemy import String, Text, DateTime, ForeignKey, Index, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base


class ChannelConsent(Base):
    __tablename__ = "channel_consents"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    lead_id: Mapped[str] = mapped_column(String, ForeignKey("leads.id", ondelete="CASCADE"), nullable=False)
    channel: Mapped[str] = mapped_column(String, nullable=False)
    consent_status: Mapped[str] = mapped_column(String, nullable=False, server_default="UNKNOWN")
    opt_in_source: Mapped[str | None] = mapped_column(String, nullable=True)
    opt_in_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    call_permission_status: Mapped[str | None] = mapped_column(String, nullable=True, server_default="NONE")
    permission_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    permission_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    lead = relationship("Lead", lazy="selectin")

    __table_args__ = (
        Index("uq_channel_consents_lead_channel", "lead_id", "channel", unique=True),
        Index("ix_channel_consents_consent_status", "consent_status"),
    )
