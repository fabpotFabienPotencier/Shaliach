"""
Inbound Email Processing background task.
Classifies prospect inbound replies with Groq AI, generates draft responses,
and updates CRM pipeline stages.
"""

from datetime import datetime, timezone
import logging
from sqlalchemy import select, update
from sqlalchemy.orm import selectinload

from app.database import async_session_factory
from app.models.lead import Lead
from app.models.conversation import Conversation, InboundMessage
from app.models.suppression import SuppressionEntry
from app.enums import AssigneeType, FollowUpStatus, ReplyClassification, ValidationStatus, CrmStatus
from app.services.ai_sales_agent import AISalesAgentService
from app.services.follow_up_service import FollowUpService
from app.services.realtime_hub import publish_realtime_event
from ..ai_provider import GroqAiProvider

logger = logging.getLogger("shaliach.worker.inbound")


async def process_inbound_reply(
    ctx: dict,
    recipient_email: str,
    subject: str,
    body: str,
    provider_message_id: str | None = None,
    attachments: list[dict] | None = None,
    from_name: str | None = None,
    inbound_message_id: str | None = None,
) -> dict:
    logger.info(f"Processing inbound reply from {recipient_email}")
    normalized = recipient_email.lower().strip()

    async with async_session_factory() as db:
        # 1. Locate or create Lead
        stmt = select(Lead).where(Lead.normalized_email == normalized)
        lead = (await db.execute(stmt)).scalar_one_or_none()

        if not lead:
            lead = Lead(
                email=recipient_email,
                normalized_email=normalized,
                business_name=normalized.split("@")[1] if "@" in normalized else "Unknown Business",
                validation_status=ValidationStatus.VALID.value,
                crm_status=CrmStatus.REPLIED.value,
            )
            db.add(lead)
            await db.flush()

        # 2. Locate or create Conversation
        conv_stmt = (
            select(Conversation)
            .options(
                selectinload(Conversation.inbound_messages),
            )
            .where(Conversation.lead_id == lead.id)
        )
        conversation = (await db.execute(conv_stmt)).scalar_one_or_none()

        if not conversation:
            conversation = Conversation(
                lead_id=lead.id,
                subject=subject or f"Conversation with {lead.business_name}",
                last_message_at=datetime.now(timezone.utc),
                message_count=1,
            )
            db.add(conversation)
            await db.flush()
        else:
            conversation.last_message_at = datetime.now(timezone.utc)
            conversation.message_count = (conversation.message_count or 0) + 1

        # 3. AI Reply Classification with Groq
        ai = GroqAiProvider()
        try:
            classification_res = await ai.classify_reply(
                from_email=recipient_email,
                subject=subject,
                body=body,
            )
            classification = classification_res.get("classification", "UNKNOWN")
            confidence = float(classification_res.get("confidence", 0.8))
        except Exception as e:
            logger.warning(f"Classification failed ({e}), defaulting to INTERESTED")
            classification = "INTERESTED"
            confidence = 0.7

        # 4. Handle Unsubscribe or Complaint
        if classification in (ReplyClassification.UNSUBSCRIBE.value, ReplyClassification.COMPLAINT.value):
            supp_check = await db.execute(
                select(SuppressionEntry).where(SuppressionEntry.normalized_email == normalized)
            )
            if not supp_check.scalar_one_or_none():
                supp = SuppressionEntry(
                    normalized_email=normalized,
                    reason=f"INBOUND_CLASSIFICATION: {classification}",
                    source="AI_CLASSIFICATION",
                )
                db.add(supp)

            lead.validation_status = ValidationStatus.SUPPRESSED.value
            lead.crm_status = CrmStatus.SUPPRESSED.value

        # 5. Grounded FixHubTech AI Sales Agent Reply + Guardrails + Follow-Up Cancellation
        fup_svc = FollowUpService(db)
        lead.last_reply_at = datetime.now(timezone.utc)
        if classification in (ReplyClassification.UNSUBSCRIBE.value, ReplyClassification.COMPLAINT.value):
            await fup_svc.cancel_pending_for_lead(
                lead.id,
                cancel_status=FollowUpStatus.CANCELLED_OPT_OUT.value,
                outcome=f"Opt-out/complaint on email ({classification})",
            )
        else:
            await fup_svc.cancel_pending_for_lead(
                lead.id,
                cancel_status=FollowUpStatus.CANCELLED_REPLY.value,
                outcome="Prospect replied via email",
            )

        reply_res = {}
        escalation_info = {"needsEscalation": False, "reasons": []}
        try:
            att_note = f"\n[Prospect attached {len(attachments)} file(s): {', '.join(a.get('filename', 'file') for a in attachments)}]" if attachments else ""
            thread_history = [
                {"sender": recipient_email, "body": f"{body}{att_note}", "sentAt": datetime.now(timezone.utc).isoformat()}
            ]
            sales_agent = AISalesAgentService(db)
            grounded = await sales_agent.generate_grounded_reply(
                prospect_message=f"{body}{att_note}",
                lead=lead,
                channel="EMAIL",
                thread_history=thread_history,
            )
            reply_res = {
                "subject": grounded.get("subject") or f"Re: {subject}",
                "textBody": grounded.get("replyText") or "",
            }
            escalation_info = grounded.get("escalation") or escalation_info
            if escalation_info.get("needsEscalation") and conversation:
                conversation.assigned_to = AssigneeType.HUMAN.value
                conversation.ai_enabled = False
                conversation.ai_paused_reason = escalation_info.get("primaryReason")
        except Exception as e:
            logger.warning(f"Grounded sales agent fallback ({e}), using template")
            reply_res = {
                "textBody": f"Hi {lead.first_name or ''},\n\nThanks for reaching out! What does your schedule look like for a brief conversation this week?\n\nBest,\nJoshua Caleb",
            }

        # 6. Update or Create InboundMessage
        inbound_msg = None
        if inbound_message_id:
            msg_stmt = select(InboundMessage).where(InboundMessage.id == inbound_message_id)
            inbound_msg = (await db.execute(msg_stmt)).scalar_one_or_none()

        if inbound_msg:
            inbound_msg.classification = classification
            inbound_msg.classification_confidence = confidence
            if reply_res.get("textBody"):
                inbound_msg.ai_draft_reply = reply_res.get("textBody")
        else:
            inbound_msg = InboundMessage(
                conversation_id=conversation.id,
                lead_id=lead.id,
                from_email=recipient_email,
                from_name=from_name or lead.first_name,
                to_email="outreach@fixhubtech.com",
                subject=subject,
                text_body=body,
                classification=classification,
                classification_confidence=confidence,
                ai_draft_reply=reply_res.get("textBody", ""),
                ai_draft_reply_approved=False,
                attachments=attachments or [],
                received_at=datetime.now(timezone.utc),
            )
            db.add(inbound_msg)

        # 7. Update CRM Stage
        if classification == ReplyClassification.INTERESTED.value:
            lead.crm_status = CrmStatus.INTERESTED.value
        elif classification == ReplyClassification.MEETING_REQUEST.value:
            lead.crm_status = CrmStatus.MEETING_REQUESTED.value
        elif classification == ReplyClassification.NOT_INTERESTED.value:
            lead.crm_status = CrmStatus.LOST.value
        else:
            lead.crm_status = CrmStatus.REPLIED.value

        await db.commit()

        # 8. Dispatch Instant Alert to Telegram & Real-time SSE
        try:
            await publish_realtime_event(
                "email.inbound",
                {
                    "conversationId": conversation.id if conversation else None,
                    "leadId": lead.id,
                    "classification": classification,
                    "escalation": escalation_info,
                },
            )
            from app.services.telegram_service import get_telegram_service
            tg = get_telegram_service()
            if escalation_info.get("needsEscalation"):
                await tg.notify_escalation(
                    business_name=lead.business_name or recipient_email,
                    contact=recipient_email,
                    channel="EMAIL",
                    reasons=escalation_info.get("reasons", []),
                    prospect_message=body,
                    suggested_reply=reply_res.get("textBody"),
                )
            else:
                await tg.notify_inbound_reply(
                    business_name=lead.business_name,
                    from_name=from_name or lead.first_name,
                    from_email=recipient_email,
                    subject=subject,
                    body=body,
                    classification=classification,
                    conversation_id=conversation.id if conversation else None,
                    ai_draft_reply=reply_res.get("textBody"),
                )
        except Exception as tg_err:
            logger.warning(f"Could not dispatch Telegram alert for inbound reply: {tg_err}")

    logger.info(f"Inbound reply classified as {classification}")
    return {"success": True, "classification": classification}

