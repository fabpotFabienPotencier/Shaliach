"""Inbox conversations service."""

import logging
import secrets
from datetime import datetime, timezone
from sqlalchemy import select, func, desc, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..config import get_settings
from ..models.channel_consent import ChannelConsent
from ..models.conversation import Conversation, InboundMessage, WhatsAppMessage
from ..models.lead import Lead
from ..models.email import EmailMessage
from ..models.suppression import SuppressionEntry
from ..models.sender_profile import SenderProfile
from ..models.user import User
from ..schemas.inbox import SendReplySchema, ComposeMessageSchema
from ..enums import AssigneeType, ChannelType, EmailStatus, FollowUpStatus, ValidationStatus, CrmStatus
from ..errors import NotFoundError, ValidationError, ErrorCode
from ..queue import get_queue
from .audit_service import AuditService
from .follow_up_service import FollowUpService
from .inbound_parser import html_to_clean_text, looks_like_html
from .whatsapp_service import is_within_24h_window


def _sanitize_email_text(text_body: str | None, html_body: str | None = None) -> str:
    if text_body and not looks_like_html(text_body):
        return text_body
    if text_body and looks_like_html(text_body):
        return html_to_clean_text(text_body)
    if html_body:
        return html_to_clean_text(html_body)
    return text_body or ""

logger = logging.getLogger("shaliach.inbox")


class InboxService:
    def __init__(self, db: AsyncSession, audit: AuditService):
        self.db = db
        self.audit = audit

    async def list_conversations(self, limit: int = 50, offset: int = 0, view: str = "ALL", channel: str = "ALL") -> dict:
        stmt = (
            select(Conversation)
            .options(
                selectinload(Conversation.lead),
                selectinload(Conversation.inbound_messages),
                selectinload(Conversation.whatsapp_messages),
            )
            .order_by(desc(Conversation.last_message_at))
        )
        if channel and channel != "ALL":
            stmt = stmt.where(Conversation.channel == channel)

        convs = (await self.db.execute(stmt)).scalars().all()

        filtered = []
        for c in convs:
            stage = c.lead.crm_status if c.lead else ""
            if view == "UNREAD" and (c.unread_count or 0) <= 0:
                continue
            elif view == "AI" and not (c.ai_enabled and c.assigned_to == AssigneeType.AI.value):
                continue
            elif view == "HUMAN" and c.assigned_to != AssigneeType.HUMAN.value:
                continue
            elif view == "QUALIFIED" and stage not in (
                CrmStatus.QUALIFIED.value,
                CrmStatus.INTERESTED.value,
                CrmStatus.MEETING_REQUESTED.value,
                CrmStatus.NEGOTIATION.value,
                CrmStatus.PROPOSAL_SENT.value,
            ):
                continue
            elif view == "FOLLOW_UPS" and stage not in (CrmStatus.CONTACTED.value, CrmStatus.FOLLOW_UP.value):
                continue
            elif view == "CLOSED" and stage not in (CrmStatus.WON.value, CrmStatus.LOST.value):
                continue
            filtered.append(c)

        total_count = len(filtered)
        convs_page = filtered[offset : offset + limit]

        items = []
        lead_ids_without_msgs = [c.lead_id for c in convs_page if not c.inbound_messages and not c.whatsapp_messages]
        out_messages_by_lead = {}
        if lead_ids_without_msgs:
            out_stmt = (
                select(EmailMessage)
                .where(EmailMessage.lead_id.in_(lead_ids_without_msgs))
                .order_by(desc(EmailMessage.created_at))
            )
            out_res = (await self.db.execute(out_stmt)).scalars().all()
            for em in out_res:
                if em.lead_id not in out_messages_by_lead:
                    out_messages_by_lead[em.lead_id] = em

        for c in convs_page:
            last_wa = c.whatsapp_messages[-1] if c.whatsapp_messages else None
            last_in = c.inbound_messages[-1] if c.inbound_messages else None
            out_msg = out_messages_by_lead.get(c.lead_id) if (not last_in and not last_wa) else None

            last_msg_data = None
            if c.channel == ChannelType.WHATSAPP.value and last_wa:
                last_msg_data = {
                    "id": last_wa.id,
                    "subject": c.subject,
                    "textBody": last_wa.text_body,
                    "receivedAt": last_wa.created_at.isoformat() if last_wa.created_at else None,
                    "classification": last_wa.classification,
                    "isOutgoing": last_wa.direction == "OUTBOUND",
                    "status": last_wa.status,
                    "messageType": last_wa.message_type,
                }
            elif last_in:
                last_msg_data = {
                    "id": last_in.id,
                    "subject": last_in.subject,
                    "textBody": _sanitize_email_text(last_in.text_body, last_in.html_body),
                    "receivedAt": last_in.received_at.isoformat() if last_in.received_at else None,
                    "classification": last_in.classification,
                    "isOutgoing": False,
                }
            elif out_msg:
                last_msg_data = {
                    "id": out_msg.id,
                    "subject": out_msg.subject,
                    "textBody": _sanitize_email_text(out_msg.text_body, out_msg.html_body),
                    "receivedAt": (out_msg.sent_at or out_msg.created_at).isoformat() if (out_msg.sent_at or out_msg.created_at) else None,
                    "classification": None,
                    "isOutgoing": True,
                }

            items.append({
                "id": c.id,
                "leadId": c.lead_id,
                "subject": c.subject,
                "channel": c.channel,
                "assignedTo": c.assigned_to,
                "aiEnabled": bool(c.ai_enabled),
                "aiPausedReason": c.ai_paused_reason,
                "unreadCount": c.unread_count or 0,
                "waWindowExpiresAt": c.wa_window_expires_at.isoformat() if c.wa_window_expires_at else None,
                "within24hWindow": is_within_24h_window(c.wa_window_expires_at),
                "messageCount": c.message_count,
                "lastMessageAt": c.last_message_at.isoformat() if c.last_message_at else None,
                "createdAt": c.created_at.isoformat() if c.created_at else None,
                "lead": {
                    "id": c.lead.id,
                    "businessName": c.lead.business_name,
                    "email": c.lead.email,
                    "phone": c.lead.phone,
                    "whatsappNumber": c.lead.whatsapp_number,
                    "firstName": c.lead.first_name,
                    "category": c.lead.category,
                    "city": c.lead.city,
                    "country": c.lead.country,
                    "leadScore": c.lead.lead_score,
                    "priority": c.lead.priority,
                    "crmStatus": c.lead.crm_status,
                } if c.lead else None,
                "lastMessage": last_msg_data,
            })

        return {"items": items, "totalCount": total_count}

    async def get_conversation_by_id(self, conversation_id: str) -> dict:
        stmt = (
            select(Conversation)
            .options(
                selectinload(Conversation.lead),
                selectinload(Conversation.inbound_messages),
                selectinload(Conversation.whatsapp_messages),
            )
            .where(Conversation.id == conversation_id)
        )
        result = await self.db.execute(stmt)
        c = result.scalar_one_or_none()
        if not c:
            raise NotFoundError("Conversation", conversation_id)

        if c.unread_count and c.unread_count > 0:
            c.unread_count = 0
            await self.db.commit()

        inbound = []
        for msg in c.inbound_messages:
            parsed_draft = None
            if msg.ai_draft_reply:
                try:
                    import json
                    parsed_draft = json.loads(msg.ai_draft_reply) if isinstance(msg.ai_draft_reply, str) and msg.ai_draft_reply.startswith("{") else {"subject": f"Re: {msg.subject}", "textBody": msg.ai_draft_reply}
                except Exception:
                    parsed_draft = {"subject": f"Re: {msg.subject}", "textBody": msg.ai_draft_reply}

            inbound.append({
                "id": msg.id,
                "fromEmail": msg.from_email,
                "fromName": msg.from_name,
                "toEmail": msg.to_email,
                "subject": msg.subject,
                "textBody": _sanitize_email_text(msg.text_body, msg.html_body),
                "htmlBody": msg.html_body,
                "classification": msg.classification,
                "classificationConfidence": msg.classification_confidence,
                "aiDraftReply": msg.ai_draft_reply,
                "draftReply": parsed_draft,
                "aiDraftReplyApproved": msg.ai_draft_reply_approved,
                "quotedText": _sanitize_email_text(getattr(msg, "quoted_text", None)) if getattr(msg, "quoted_text", None) else None,
                "attachments": getattr(msg, "attachments", []) or [],
                "receivedAt": msg.received_at.isoformat() if msg.received_at else None,
            })

        # Get outgoing emails for this lead
        out_stmt = (
            select(EmailMessage)
            .where(EmailMessage.lead_id == c.lead_id)
            .order_by(EmailMessage.created_at.asc())
        )
        out_res = await self.db.execute(out_stmt)
        email_messages = [
            {
                "id": em.id,
                "fromEmail": em.from_email,
                "fromName": em.from_name,
                "toEmail": em.to_email,
                "subject": em.subject,
                "textBody": _sanitize_email_text(em.text_body, em.html_body),
                "htmlBody": em.html_body,
                "attachments": getattr(em, "attachments", []) or [],
                "status": em.status,
                "sentAt": em.sent_at.isoformat() if em.sent_at else None,
                "createdAt": em.created_at.isoformat() if em.created_at else None,
            }
            for em in out_res.scalars().all()
        ]

        wa_consent = (
            await self.db.execute(
                select(ChannelConsent).where(
                    ChannelConsent.lead_id == c.lead_id,
                    ChannelConsent.channel == ChannelType.WHATSAPP.value,
                )
            )
        ).scalar_one_or_none()

        whatsapp_messages = [
            {
                "id": wm.id,
                "waMessageId": wm.wa_message_id,
                "direction": wm.direction,
                "messageType": wm.message_type,
                "fromNumber": wm.from_number,
                "toNumber": wm.to_number,
                "textBody": wm.text_body,
                "mediaUrl": wm.media_url,
                "mediaMimeType": wm.media_mime_type,
                "mediaFilename": wm.media_filename,
                "interactivePayload": wm.interactive_payload,
                "templateName": wm.template_name,
                "status": wm.status,
                "errorMessage": wm.error_message,
                "sentBy": wm.sent_by,
                "replyToWaMessageId": wm.reply_to_wa_message_id,
                "classification": wm.classification,
                "createdAt": wm.created_at.isoformat() if wm.created_at else None,
            }
            for wm in sorted(c.whatsapp_messages or [], key=lambda x: x.created_at or datetime.min.replace(tzinfo=timezone.utc))
        ]

        return {
            "id": c.id,
            "leadId": c.lead_id,
            "subject": c.subject,
            "channel": c.channel,
            "assignedTo": c.assigned_to,
            "aiEnabled": bool(c.ai_enabled),
            "aiPausedReason": c.ai_paused_reason,
            "unreadCount": c.unread_count or 0,
            "waWindowExpiresAt": c.wa_window_expires_at.isoformat() if c.wa_window_expires_at else None,
            "within24hWindow": is_within_24h_window(c.wa_window_expires_at),
            "whatsappConsentStatus": wa_consent.consent_status if wa_consent else "UNKNOWN",
            "messageCount": c.message_count,
            "lastMessageAt": c.last_message_at.isoformat() if c.last_message_at else None,
            "createdAt": c.created_at.isoformat() if c.created_at else None,
            "lead": {
                "id": c.lead.id,
                "businessName": c.lead.business_name,
                "email": c.lead.email,
                "phone": c.lead.phone,
                "whatsappNumber": c.lead.whatsapp_number,
                "website": c.lead.website,
                "category": c.lead.category,
                "city": c.lead.city,
                "state": c.lead.state,
                "country": c.lead.country,
                "firstName": c.lead.first_name,
                "notes": c.lead.notes,
                "leadScore": c.lead.lead_score,
                "priority": c.lead.priority,
                "websiteStatus": c.lead.website_status,
                "researchSummary": c.lead.research_summary,
                "scoreBreakdown": c.lead.score_breakdown,
                "crmStatus": c.lead.crm_status,
                "expectedRevenue": float(c.lead.expected_revenue) if c.lead.expected_revenue is not None else None,
                "confirmedRevenue": float(c.lead.confirmed_revenue) if c.lead.confirmed_revenue is not None else None,
            } if c.lead else None,
            "inboundMessages": inbound,
            "emailMessages": email_messages,
            "whatsappMessages": whatsapp_messages,
        }

    async def set_assignment(
        self,
        conversation_id: str,
        assigned_to: str,
        ai_enabled: bool,
        reason: str | None = None,
        user_id: str | None = None,
    ) -> dict:
        c = (await self.db.execute(select(Conversation).where(Conversation.id == conversation_id))).scalar_one_or_none()
        if not c:
            raise NotFoundError("Conversation", conversation_id)

        c.assigned_to = assigned_to.upper()
        c.ai_enabled = bool(ai_enabled)
        c.ai_paused_reason = reason
        await self.db.commit()

        # If human takes over, pause pending follow-ups automatically
        if c.assigned_to == AssigneeType.HUMAN.value or not c.ai_enabled:
            await FollowUpService(self.db).cancel_pending_for_lead(
                c.lead_id,
                cancel_status=FollowUpStatus.PAUSED_HUMAN.value,
                outcome="Human operator took over conversation",
            )

        await self.audit.log(
            action="CONVERSATION_ASSIGNMENT",
            entity_type="Conversation",
            entity_id=conversation_id,
            user_id=user_id,
            metadata={"assignedTo": c.assigned_to, "aiEnabled": c.ai_enabled, "reason": reason},
        )
        return {
            "id": c.id,
            "assignedTo": c.assigned_to,
            "aiEnabled": c.ai_enabled,
            "aiPausedReason": c.ai_paused_reason,
        }

    async def send_reply(self, conversation_id: str, dto: SendReplySchema, user_id: str | None = None) -> dict:
        stmt = (
            select(Conversation)
            .options(selectinload(Conversation.lead))
            .where(Conversation.id == conversation_id)
        )
        result = await self.db.execute(stmt)
        c = result.scalar_one_or_none()
        if not c:
            raise NotFoundError("Conversation", conversation_id)

        # Check suppression
        supp_stmt = select(SuppressionEntry).where(SuppressionEntry.normalized_email == c.lead.normalized_email)
        supp = (await self.db.execute(supp_stmt)).scalar_one_or_none()
        if supp:
            raise ValidationError("Cannot send reply: prospect email is suppressed")

        # Look up SenderProfile (custom or default)
        settings = get_settings()
        sender_profile = None
        if dto.senderProfileId:
            sp_stmt = select(SenderProfile).where(SenderProfile.id == dto.senderProfileId)
            sender_profile = (await self.db.execute(sp_stmt)).scalar_one_or_none()
        if not sender_profile:
            sp_stmt = select(SenderProfile).where(SenderProfile.is_default == True)
            sender_profile = (await self.db.execute(sp_stmt)).scalar_one_or_none()

        user = None
        if user_id:
            user = (await self.db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()

        from_email = sender_profile.from_email if (sender_profile and sender_profile.from_email) else settings.RESEND_FROM_EMAIL
        from_name = sender_profile.from_name if (sender_profile and sender_profile.from_name) else (user.name if user and user.name else "Outreach Team")
        reply_to_email = sender_profile.reply_to_email if (sender_profile and sender_profile.reply_to_email) else settings.RESEND_REPLY_TO

        # Create outgoing EmailMessage
        idempotency_key = secrets.token_hex(16)
        email_message = EmailMessage(
            lead_id=c.lead_id,
            from_email=from_email,
            from_name=from_name,
            reply_to_email=reply_to_email,
            to_email=c.lead.email,
            subject=dto.subject,
            text_body=dto.bodyText,
            html_body=dto.bodyHtml,
            attachments=dto.attachments or [],
            status=EmailStatus.APPROVED.value,
            idempotency_key=idempotency_key,
        )
        self.db.add(email_message)

        c.last_message_at = datetime.now(timezone.utc)
        c.message_count = (c.message_count or 0) + 1

        if dto.crmStatus:
            c.lead.crm_status = dto.crmStatus.value

        await self.db.commit()

        # Enqueue sending task
        try:
            queue = await get_queue()
            await queue.enqueue_job(
                "send_reply",
                email_message_id=email_message.id,
                conversation_id=conversation_id,
                lead_id=c.lead_id,
                _job_id=f"reply-{email_message.id}",
            )
        except Exception as e:
            logger.warning(f"Could not enqueue reply in ARQ: {e}")

        await self.audit.log(
            action="SEND_CONVERSATION_REPLY",
            entity_type="Conversation",
            entity_id=conversation_id,
            user_id=user_id,
            metadata={"subject": dto.subject, "crmStatus": dto.crmStatus.value if dto.crmStatus else None},
        )

        return {"success": True, "emailMessageId": email_message.id}

    async def compose_message(self, dto: ComposeMessageSchema, user_id: str | None = None) -> dict:
        normalized = dto.toEmail.lower().strip()

        # Check suppression
        supp_stmt = select(SuppressionEntry).where(SuppressionEntry.normalized_email == normalized)
        supp = (await self.db.execute(supp_stmt)).scalar_one_or_none()
        if supp:
            raise ValidationError("Cannot send email: recipient address is globally suppressed")

        # Find or create lead
        lead_stmt = select(Lead).where(Lead.normalized_email == normalized)
        lead = (await self.db.execute(lead_stmt)).scalar_one_or_none()
        if not lead:
            lead = Lead(
                email=dto.toEmail.strip(),
                normalized_email=normalized,
                business_name=normalized.split("@")[0].replace(".", " ").replace("-", " ").title(),
                validation_status=ValidationStatus.VALID.value,
                crm_status=dto.crmStatus.value if dto.crmStatus else CrmStatus.CONTACTED.value,
            )
            self.db.add(lead)
            await self.db.flush()
        elif dto.crmStatus:
            lead.crm_status = dto.crmStatus.value

        # Find or create conversation
        conv_stmt = select(Conversation).where(Conversation.lead_id == lead.id)
        conv = (await self.db.execute(conv_stmt)).scalar_one_or_none()
        if not conv:
            conv = Conversation(
                lead_id=lead.id,
                subject=dto.subject,
                message_count=1,
                last_message_at=datetime.now(timezone.utc),
            )
            self.db.add(conv)
            await self.db.flush()
        else:
            conv.message_count = (conv.message_count or 0) + 1
            conv.last_message_at = datetime.now(timezone.utc)

        # Look up SenderProfile (custom or default)
        settings = get_settings()
        sender_profile = None
        if dto.senderProfileId:
            sp_stmt = select(SenderProfile).where(SenderProfile.id == dto.senderProfileId)
            sender_profile = (await self.db.execute(sp_stmt)).scalar_one_or_none()
        if not sender_profile:
            sp_stmt = select(SenderProfile).where(SenderProfile.is_default == True)
            sender_profile = (await self.db.execute(sp_stmt)).scalar_one_or_none()

        user = None
        if user_id:
            user = (await self.db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()

        from_email = sender_profile.from_email if (sender_profile and sender_profile.from_email) else settings.RESEND_FROM_EMAIL
        from_name = sender_profile.from_name if (sender_profile and sender_profile.from_name) else (user.name if user and user.name else "Outreach Team")
        reply_to_email = sender_profile.reply_to_email if (sender_profile and sender_profile.reply_to_email) else settings.RESEND_REPLY_TO

        body_html = dto.bodyHtml or f"<p>{dto.bodyText.replace(chr(10), '<br/>')}</p>"

        # Create outgoing EmailMessage
        idempotency_key = secrets.token_hex(16)
        email_message = EmailMessage(
            lead_id=lead.id,
            from_email=from_email,
            from_name=from_name,
            reply_to_email=reply_to_email,
            to_email=lead.email,
            subject=dto.subject,
            text_body=dto.bodyText,
            html_body=body_html,
            attachments=dto.attachments or [],
            status=EmailStatus.APPROVED.value,
            idempotency_key=idempotency_key,
        )
        self.db.add(email_message)
        await self.db.commit()

        # Enqueue sending task
        try:
            queue = await get_queue()
            await queue.enqueue_job(
                "send_reply",
                email_message_id=email_message.id,
                conversation_id=conv.id,
                lead_id=lead.id,
                _job_id=f"direct-{email_message.id}",
            )
        except Exception as e:
            logger.warning(f"Could not enqueue direct email in ARQ: {e}")

        await self.audit.log(
            action="COMPOSE_DIRECT_EMAIL",
            entity_type="Conversation",
            entity_id=conv.id,
            user_id=user_id,
            metadata={"toEmail": lead.email, "subject": dto.subject},
        )

        return {"success": True, "conversationId": conv.id, "emailMessageId": email_message.id}

    async def delete_conversation(self, conversation_id: str, user_id: str | None = None) -> dict:
        stmt = select(Conversation).where(Conversation.id == conversation_id)
        conv = (await self.db.execute(stmt)).scalar_one_or_none()
        if not conv:
            raise NotFoundError("Conversation", conversation_id)

        await self.db.delete(conv)
        await self.db.commit()

        await self.audit.log(
            action="DELETE_CONVERSATION",
            entity_type="Conversation",
            entity_id=conversation_id,
            user_id=user_id,
        )
        return {"success": True}
