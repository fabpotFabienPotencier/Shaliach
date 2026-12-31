"""
Shaliach AI — Intelligent Multi-Attempt Follow-Up Engine.
Schedules follow-ups, cancels automatically on reply or opt-out,
pauses on human takeover, and respects channel/consent/24h window rules.
"""

from datetime import datetime, timedelta, timezone
import logging
from typing import Any
from sqlalchemy import select, and_, update, desc
from sqlalchemy.ext.asyncio import AsyncSession

from ..enums import AssigneeType, ChannelType, CrmStatus, EmailStatus, FollowUpStatus, ValidationStatus
from ..models.conversation import Conversation
from ..models.email import EmailMessage
from ..models.follow_up import FollowUpTask
from ..models.lead import Lead
from ..models.setting import Setting
from ..models.suppression import SuppressionEntry

logger = logging.getLogger("shaliach.follow_up")


class FollowUpService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_rules(self) -> dict[str, int]:
        rows = (
            await self.db.execute(
                select(Setting).where(Setting.key.in_(["followup_delay_days", "followup_max_attempts"]))
            )
        ).scalars().all()
        cfg = {r.key: r.value for r in rows}
        try:
            delay_days = max(1, min(30, int(cfg.get("followup_delay_days") or 3)))
        except Exception:
            delay_days = 3
        try:
            max_attempts = max(1, min(10, int(cfg.get("followup_max_attempts") or 3)))
        except Exception:
            max_attempts = 3
        return {"delayDays": delay_days, "maxAttempts": max_attempts}

    async def schedule_follow_up(
        self,
        lead_id: str,
        conversation_id: str | None = None,
        channel: str = ChannelType.EMAIL.value,
        attempt_number: int = 1,
        delay_days: int | None = None,
        subject_hint: str | None = None,
        message_preview: str | None = None,
    ) -> FollowUpTask | None:
        rules = await self.get_rules()
        if attempt_number > rules["maxAttempts"]:
            return None

        # Prevent duplicate pending follow-ups for the same lead + channel
        existing = (
            await self.db.execute(
                select(FollowUpTask).where(
                    and_(
                        FollowUpTask.lead_id == lead_id,
                        FollowUpTask.channel == channel,
                        FollowUpTask.status == FollowUpStatus.PENDING.value,
                    )
                )
            )
        ).scalar_one_or_none()
        if existing:
            return existing

        wait_days = delay_days if delay_days is not None else rules["delayDays"]
        task = FollowUpTask(
            lead_id=lead_id,
            conversation_id=conversation_id,
            channel=channel,
            attempt_number=attempt_number,
            scheduled_at=datetime.now(timezone.utc) + timedelta(days=wait_days),
            status=FollowUpStatus.PENDING.value,
            subject_hint=subject_hint,
            message_preview=message_preview,
        )
        self.db.add(task)
        await self.db.commit()
        await self.db.refresh(task)
        return task

    async def cancel_pending_for_lead(
        self,
        lead_id: str,
        cancel_status: str = FollowUpStatus.CANCELLED_REPLY.value,
        outcome: str = "Prospect replied",
    ) -> int:
        """Immediately stop any queued follow-ups on reply, opt-out, or human takeover."""
        stmt = (
            update(FollowUpTask)
            .where(
                and_(
                    FollowUpTask.lead_id == lead_id,
                    FollowUpTask.status == FollowUpStatus.PENDING.value,
                )
            )
            .values(
                status=cancel_status,
                outcome=outcome,
                updated_at=datetime.now(timezone.utc),
            )
        )
        res = await self.db.execute(stmt)
        await self.db.commit()
        return res.rowcount or 0

    async def list_tasks(self, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        stmt = select(FollowUpTask).order_by(FollowUpTask.scheduled_at.asc()).limit(limit)
        if status and status != "ALL":
            stmt = stmt.where(FollowUpTask.status == status)
        rows = (await self.db.execute(stmt)).scalars().all()
        return [
            {
                "id": t.id,
                "leadId": t.lead_id,
                "leadName": t.lead.business_name if t.lead else "Prospect",
                "leadEmail": t.lead.email if t.lead else None,
                "leadWhatsapp": t.lead.whatsapp_number if t.lead else None,
                "conversationId": t.conversation_id,
                "channel": t.channel,
                "attemptNumber": t.attempt_number,
                "scheduledAt": t.scheduled_at.isoformat() if t.scheduled_at else None,
                "status": t.status,
                "subjectHint": t.subject_hint,
                "messagePreview": t.message_preview,
                "outcome": t.outcome,
                "sentAt": t.sent_at.isoformat() if t.sent_at else None,
            }
            for t in rows
        ]

    async def check_task_eligibility(self, task: FollowUpTask) -> tuple[bool, str | None, str | None]:
        """Verify suppression, human takeover, and reply state before executing a scheduled follow-up."""
        lead = (await self.db.execute(select(Lead).where(Lead.id == task.lead_id))).scalar_one_or_none()
        if not lead:
            return False, FollowUpStatus.FAILED.value, "Lead record not found"

        if lead.validation_status == ValidationStatus.SUPPRESSED.value or lead.crm_status == CrmStatus.SUPPRESSED.value:
            return False, FollowUpStatus.CANCELLED_OPT_OUT.value, "Lead suppressed/opted out"

        if lead.normalized_email:
            supp = (
                await self.db.execute(
                    select(SuppressionEntry.id).where(SuppressionEntry.normalized_email == lead.normalized_email).limit(1)
                )
            ).scalar_one_or_none()
            if supp:
                return False, FollowUpStatus.CANCELLED_OPT_OUT.value, "Email in global suppression table"

        if lead.last_reply_at is not None and lead.last_contacted_at and lead.last_reply_at >= lead.last_contacted_at:
            return False, FollowUpStatus.CANCELLED_REPLY.value, "Prospect already replied"

        if task.conversation_id:
            conv = (
                await self.db.execute(select(Conversation).where(Conversation.id == task.conversation_id))
            ).scalar_one_or_none()
            if conv and (conv.assigned_to == AssigneeType.HUMAN.value or not conv.ai_enabled):
                return False, FollowUpStatus.PAUSED_HUMAN.value, "Paused because human operator took over conversation"

        return True, None, None
