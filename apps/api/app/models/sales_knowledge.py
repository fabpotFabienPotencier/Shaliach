"""Sales knowledge base and pricing guardrails model."""

import uuid
from datetime import datetime
from sqlalchemy import String, Float, Boolean, Text, DateTime, Index, func
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class SalesKnowledge(Base):
    __tablename__ = "sales_knowledge"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    category: Mapped[str] = mapped_column(String, nullable=False, server_default="SERVICE")
    title: Mapped[str] = mapped_column(String, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    currency: Mapped[str] = mapped_column(String, nullable=False, server_default="NGN")
    standard_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    min_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_discount_pct: Mapped[float | None] = mapped_column(Float, nullable=True, server_default="0")
    delivery_timeline: Mapped[str | None] = mapped_column(String, nullable=True)
    requires_manual_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_sales_knowledge_category", "category"),
        Index("ix_sales_knowledge_is_active", "is_active"),
    )
