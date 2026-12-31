import uuid
from datetime import datetime

from sqlalchemy import String, Integer, Float, Boolean, Text, DateTime, JSON, ForeignKey, Index, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    lead_id: Mapped[str] = mapped_column(String, ForeignKey("leads.id"), nullable=False)
    subject: Mapped[str] = mapped_column(String, nullable=False)
    channel: Mapped[str] = mapped_column(String, nullable=False, server_default="EMAIL")
    assigned_to: Mapped[str] = mapped_column(String, nullable=False, server_default="AI")
    ai_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    ai_paused_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    unread_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    wa_window_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    external_thread_id: Mapped[str | None] = mapped_column(String, nullable=True)
    last_message_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    message_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    # Relationships
    lead = relationship("Lead", back_populates="conversations", lazy="selectin")
    inbound_messages = relationship("InboundMessage", back_populates="conversation", lazy="selectin", cascade="all, delete-orphan")
    whatsapp_messages = relationship("WhatsAppMessage", back_populates="conversation", lazy="selectin", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_conversations_lead_id", "lead_id"),
        Index("ix_conversations_last_message_at", "last_message_at"),
        Index("ix_conversations_channel", "channel"),
        Index("ix_conversations_assigned_to", "assigned_to"),
        Index("ix_conversations_external_thread_id", "external_thread_id"),
    )


class InboundMessage(Base):
    __tablename__ = "inbound_messages"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    conversation_id: Mapped[str] = mapped_column(String, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False)
    lead_id: Mapped[str] = mapped_column(String, ForeignKey("leads.id"), nullable=False)

    from_email: Mapped[str] = mapped_column(String, nullable=False)
    from_name: Mapped[str | None] = mapped_column(String, nullable=True)
    to_email: Mapped[str] = mapped_column(String, nullable=False)
    subject: Mapped[str] = mapped_column(String, nullable=False)
    text_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    quoted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    html_body: Mapped[str | None] = mapped_column(Text, nullable=True)

    classification: Mapped[str | None] = mapped_column(String, nullable=True)
    classification_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)

    ai_draft_reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_draft_reply_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    attachments: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True, server_default="[]")

    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    conversation = relationship("Conversation", back_populates="inbound_messages", lazy="selectin")
    lead = relationship("Lead", back_populates="inbound_messages", lazy="selectin")

    __table_args__ = (
        Index("ix_inbound_messages_conversation_id", "conversation_id"),
        Index("ix_inbound_messages_lead_id", "lead_id"),
        Index("ix_inbound_messages_classification", "classification"),
        Index("ix_inbound_messages_received_at", "received_at"),
    )


class WhatsAppMessage(Base):
    __tablename__ = "whatsapp_messages"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    conversation_id: Mapped[str] = mapped_column(String, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False)
    lead_id: Mapped[str] = mapped_column(String, ForeignKey("leads.id", ondelete="CASCADE"), nullable=False)
    wa_message_id: Mapped[str | None] = mapped_column(String, unique=True, nullable=True)

    direction: Mapped[str] = mapped_column(String, nullable=False, server_default="INBOUND")
    message_type: Mapped[str] = mapped_column(String, nullable=False, server_default="text")
    from_number: Mapped[str | None] = mapped_column(String, nullable=True)
    to_number: Mapped[str | None] = mapped_column(String, nullable=True)
    text_body: Mapped[str | None] = mapped_column(Text, nullable=True)

    media_id: Mapped[str | None] = mapped_column(String, nullable=True)
    media_r2_key: Mapped[str | None] = mapped_column(String, nullable=True)
    media_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    media_mime_type: Mapped[str | None] = mapped_column(String, nullable=True)
    media_filename: Mapped[str | None] = mapped_column(String, nullable=True)

    interactive_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    template_name: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False, server_default="RECEIVED")
    error_code: Mapped[str | None] = mapped_column(String, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_by: Mapped[str] = mapped_column(String, nullable=False, server_default="LEAD")
    reply_to_wa_message_id: Mapped[str | None] = mapped_column(String, nullable=True)
    classification: Mapped[str | None] = mapped_column(String, nullable=True)
    status_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    conversation = relationship("Conversation", back_populates="whatsapp_messages", lazy="selectin")
    lead = relationship("Lead", lazy="selectin")

    __table_args__ = (
        Index("ix_whatsapp_messages_conversation_id", "conversation_id"),
        Index("ix_whatsapp_messages_lead_id", "lead_id"),
        Index("ix_whatsapp_messages_created_at", "created_at"),
    )
