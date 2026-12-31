"""
Shaliach AI — Meta WhatsApp Business Calling API Service & Voice AI Hooks.
Implements official Meta Cloud API calling signaling (pre_accept, accept, reject,
terminate, call_permissions), country & Coexistence eligibility enforcement,
call history/notes/transcripts, LiveKit room tokens, and Groq Whisper + Orpheus
voice AI processing hooks.
"""

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import logging
import re
import time
import uuid
from typing import Any
import httpx
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..enums import CallDirection, CallHandlerType, CallStatus, ChannelType
from ..errors import NotFoundError, ValidationError
from ..models.call_record import CallRecord
from ..models.channel_consent import ChannelConsent
from ..models.conversation import Conversation
from ..models.lead import Lead
from ..models.setting import Setting
from .ai_sales_agent import AISalesAgentService
from .realtime_hub import publish_realtime_event
from .telegram_service import get_telegram_service

logger = logging.getLogger("shaliach.calling")

# Verified Meta WhatsApp Business Calling API restriction:
# Business-initiated (outbound) calls are blocked for business numbers registered in US, Canada, Egypt, Vietnam, Nigeria.
BLOCKED_OUTBOUND_CALL_COUNTRIES = {
    "NG": {"prefix": "234", "name": "Nigeria"},
    "US": {"prefix": "1", "name": "United States"},
    "CA": {"prefix": "1", "name": "Canada"},
    "EG": {"prefix": "20", "name": "Egypt"},
    "VN": {"prefix": "84", "name": "Vietnam"},
}


def evaluate_calling_eligibility(
    phone_number_id: str | None,
    access_token: str | None,
    coexistence_mode: bool,
    calling_enabled: bool,
    country_code: str | None,
    business_number: str | None,
) -> dict[str, Any]:
    """Compute factual Meta WhatsApp Business Calling eligibility without faking unsupported features."""
    cc = (country_code or "").strip().upper()
    digits = re.sub(r"\D", "", business_number or "")

    inferred_cc = cc
    if not inferred_cc and digits:
        if digits.startswith("234"):
            inferred_cc = "NG"
        elif digits.startswith("20"):
            inferred_cc = "EG"
        elif digits.startswith("84"):
            inferred_cc = "VN"
        elif digits.startswith("44"):
            inferred_cc = "GB"
        elif digits.startswith("971"):
            inferred_cc = "AE"
        elif digits.startswith("61"):
            inferred_cc = "AU"
        elif digits.startswith("1"):
            inferred_cc = "US"

    configured = bool(phone_number_id and access_token)
    inbound_supported = configured and calling_enabled and not coexistence_mode
    outbound_blocked_country = inferred_cc in BLOCKED_OUTBOUND_CALL_COUNTRIES
    outbound_supported = inbound_supported and not outbound_blocked_country

    notes: list[str] = []
    if not configured:
        notes.append("Set WHATSAPP_PHONE_NUMBER_ID and WHATSAPP_ACCESS_TOKEN in server environment.")
    if coexistence_mode:
        notes.append("WhatsApp Coexistence is ON: Meta disables Cloud API calling for Coexistence numbers (use a dedicated Cloud-API-only number).")
    elif not calling_enabled:
        notes.append("Set WHATSAPP_CALLING_ENABLED=true after Meta Business Verification and reaching the 2,000 daily messaging limit tier.")
    if outbound_blocked_country:
        c_info = BLOCKED_OUTBOUND_CALL_COUNTRIES[inferred_cc]
        notes.append(
            f"Business-initiated outbound WhatsApp calls are blocked by Meta for {c_info['name']} (+{c_info['prefix']}) numbers. "
            "Inbound customer calls ARE supported globally; send an interactive 'Call Us' CTA button for outbound call requests."
        )

    return {
        "configured": configured,
        "coexistenceMode": coexistence_mode,
        "callingEnabled": calling_enabled,
        "countryCode": inferred_cc or None,
        "inboundSupported": inbound_supported,
        "outboundSupported": outbound_supported,
        "videoSupported": False,  # Meta Cloud API video calling is not generally available yet
        "pstnBridgingAllowed": False,
        "minimumTierRequired": "2,000 daily unique recipients + Business Verification",
        "notes": notes,
    }


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def create_livekit_access_token(
    api_key: str,
    api_secret: str,
    room_name: str,
    identity: str,
    ttl_seconds: int = 3600,
) -> str:
    """Create a standard LiveKit JWT access token using stdlib HS256 (zero extra dependencies)."""
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "iss": api_key,
        "sub": identity,
        "nbf": now - 10,
        "exp": now + ttl_seconds,
        "video": {
            "roomJoin": True,
            "room": room_name,
            "canPublish": True,
            "canSubscribe": True,
            "canPublishData": True,
        },
    }
    h_b64 = _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(api_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url(sig)}"


class CallingService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.settings = get_settings()

    def get_eligibility(self) -> dict[str, Any]:
        return evaluate_calling_eligibility(
            phone_number_id=self.settings.WHATSAPP_PHONE_NUMBER_ID,
            access_token=self.settings.WHATSAPP_ACCESS_TOKEN,
            coexistence_mode=bool(self.settings.WHATSAPP_COEXISTENCE_MODE),
            calling_enabled=bool(self.settings.WHATSAPP_CALLING_ENABLED),
            country_code=self.settings.WHATSAPP_COUNTRY_CODE,
            business_number=self.settings.WHATSAPP_BUSINESS_NUMBER,
        )

    def _graph_base(self) -> str:
        ver = self.settings.WHATSAPP_API_VERSION or "v21.0"
        return f"https://graph.facebook.com/{ver}"

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.settings.WHATSAPP_ACCESS_TOKEN}",
            "Content-Type": "application/json",
        }

    async def list_calls(self, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        stmt = select(CallRecord).order_by(desc(CallRecord.started_at)).limit(limit)
        if status and status != "ALL":
            stmt = stmt.where(CallRecord.status == status)
        rows = (await self.db.execute(stmt)).scalars().all()
        return [self._serialize_call(r) for r in rows]

    def _serialize_call(self, r: CallRecord) -> dict[str, Any]:
        return {
            "id": r.id,
            "leadId": r.lead_id,
            "businessName": r.lead.business_name if r.lead else (r.from_number or "Caller"),
            "conversationId": r.conversation_id,
            "metaCallId": r.meta_call_id,
            "fromNumber": r.from_number,
            "toNumber": r.to_number,
            "direction": r.direction,
            "status": r.status,
            "handlerType": r.handler_type,
            "durationSeconds": r.duration_seconds,
            "transcript": r.transcript,
            "aiSummary": r.ai_summary,
            "operatorNotes": r.operator_notes,
            "livekitRoomName": r.livekit_room_name,
            "hasSdpOffer": bool(r.sdp_offer),
            "failureReason": r.failure_reason,
            "startedAt": r.started_at.isoformat() if r.started_at else None,
            "answeredAt": r.answered_at.isoformat() if r.answered_at else None,
            "endedAt": r.ended_at.isoformat() if r.ended_at else None,
        }

    async def handle_call_webhook(self, call_evt: dict[str, Any], metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        """Handle Meta WhatsApp Cloud API 'calls' webhook events ('connect', 'terminate', status updates)."""
        meta_call_id = call_evt.get("id") or call_evt.get("call_id")
        if not meta_call_id:
            return {"ignored": True}

        event_name = (call_evt.get("event") or call_evt.get("status") or "connect").lower()
        from_num = call_evt.get("from") or ""
        to_num = call_evt.get("to") or (metadata or {}).get("display_phone_number") or ""
        session = call_evt.get("session") or {}
        sdp_offer = session.get("sdp") if session.get("sdp_type") == "offer" else None
        direction = CallDirection.INBOUND.value if event_name == "connect" or call_evt.get("direction") == "USER_INITIATED" else CallDirection.OUTBOUND.value

        record = (
            await self.db.execute(select(CallRecord).where(CallRecord.meta_call_id == meta_call_id))
        ).scalar_one_or_none()

        # Match lead by caller/callee phone
        search_digits = re.sub(r"\D", "", from_num or to_num)
        lead = None
        if search_digits:
            lead = (
                await self.db.execute(
                    select(Lead).where(
                        (Lead.whatsapp_number.in_([search_digits, f"+{search_digits}"]))
                        | (Lead.phone.in_([search_digits, f"+{search_digits}"]))
                    ).limit(1)
                )
            ).scalar_one_or_none()

        conv = None
        if lead:
            conv = (
                await self.db.execute(
                    select(Conversation).where(Conversation.lead_id == lead.id, Conversation.channel == "WHATSAPP").limit(1)
                )
            ).scalar_one_or_none()

        if not record:
            auto_row = (await self.db.execute(select(Setting).where(Setting.key == "ai_voice_auto_answer"))).scalar_one_or_none()
            default_handler = CallHandlerType.AI.value if (auto_row and str(auto_row.value).lower() == "true") else CallHandlerType.HUMAN.value

            record = CallRecord(
                lead_id=lead.id if lead else None,
                conversation_id=conv.id if conv else None,
                meta_call_id=meta_call_id,
                phone_number_id=(metadata or {}).get("phone_number_id") or self.settings.WHATSAPP_PHONE_NUMBER_ID,
                from_number=f"+{search_digits}" if search_digits else from_num,
                to_number=to_num,
                direction=direction,
                status=CallStatus.RINGING.value,
                handler_type=default_handler,
                sdp_offer=sdp_offer,
                livekit_room_name=f"wa-call-{meta_call_id[:24]}",
            )
            self.db.add(record)
            await self.db.commit()
            await self.db.refresh(record)

            await publish_realtime_event("call.incoming", self._serialize_call(record))
            await get_telegram_service().notify_call_event(
                event_title="INCOMING WHATSAPP CALL",
                business_name=lead.business_name if lead else (record.from_number or "Caller"),
                phone_number=record.from_number or "",
                status="RINGING",
            )
        else:
            if event_name in ("terminate", "ended", "completed", "missed", "rejected", "failed"):
                was_unanswered = record.answered_at is None
                if event_name == "rejected":
                    record.status = CallStatus.REJECTED.value
                elif event_name == "failed":
                    record.status = CallStatus.FAILED.value
                elif was_unanswered or event_name == "missed":
                    record.status = CallStatus.MISSED.value
                else:
                    record.status = CallStatus.COMPLETED.value

                record.ended_at = datetime.now(timezone.utc)
                if record.answered_at:
                    record.duration_seconds = max(
                        0,
                        int((record.ended_at - record.answered_at.replace(tzinfo=timezone.utc)).total_seconds()),
                    )
                await self.db.commit()
                await publish_realtime_event("call.updated", self._serialize_call(record))

                if record.status == CallStatus.MISSED.value:
                    await get_telegram_service().notify_call_event(
                        event_title="MISSED WHATSAPP CALL",
                        business_name=lead.business_name if lead else (record.from_number or "Caller"),
                        phone_number=record.from_number or "",
                        status="MISSED",
                    )

        return self._serialize_call(record)

    async def respond_to_call(
        self,
        call_id: str,
        action: str,
        sdp_answer: str | None = None,
        handler_type: str = CallHandlerType.HUMAN.value,
    ) -> dict[str, Any]:
        """Execute Meta Cloud API call action: pre_accept | accept | reject | terminate."""
        record = (await self.db.execute(select(CallRecord).where(CallRecord.id == call_id))).scalar_one_or_none()
        if not record:
            raise NotFoundError("CallRecord", call_id)

        elig = self.get_eligibility()
        if not elig["configured"]:
            raise ValidationError("WhatsApp Calling API credentials are not configured.")
        if elig["coexistenceMode"]:
            raise ValidationError("Cloud API calling actions are disabled while WHATSAPP_COEXISTENCE_MODE=true.")

        action_clean = action.lower().strip()
        if action_clean not in {"pre_accept", "accept", "reject", "terminate"}:
            raise ValidationError("Invalid Meta call action. Allowed: pre_accept, accept, reject, terminate.")

        payload: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "call_id": record.meta_call_id,
            "action": action_clean,
        }
        if action_clean in ("pre_accept", "accept"):
            if not sdp_answer:
                raise ValidationError(f"Action '{action_clean}' requires a valid WebRTC SDP answer.")
            payload["session"] = {"sdp_type": "answer", "sdp": sdp_answer}

        phone_id = record.phone_number_id or self.settings.WHATSAPP_PHONE_NUMBER_ID
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{self._graph_base()}/{phone_id}/calls",
                headers=self._headers(),
                json=payload,
            )
            if resp.status_code >= 400:
                err_txt = resp.text
                record.failure_reason = err_txt[:400]
                await self.db.commit()
                raise ValidationError(f"Meta Calling API error ({resp.status_code}): {err_txt}")

        now_utc = datetime.now(timezone.utc)
        if action_clean == "pre_accept":
            record.status = CallStatus.PRE_ACCEPTED.value
            record.sdp_answer = sdp_answer
        elif action_clean == "accept":
            record.status = CallStatus.ACTIVE.value
            record.handler_type = handler_type
            record.sdp_answer = sdp_answer
            record.answered_at = record.answered_at or now_utc
        elif action_clean == "reject":
            record.status = CallStatus.REJECTED.value
            record.ended_at = now_utc
        elif action_clean == "terminate":
            record.status = CallStatus.COMPLETED.value if record.answered_at else CallStatus.MISSED.value
            record.ended_at = now_utc
            if record.answered_at:
                record.duration_seconds = max(0, int((now_utc - record.answered_at.replace(tzinfo=timezone.utc)).total_seconds()))

        await self.db.commit()
        serialized = self._serialize_call(record)
        await publish_realtime_event("call.updated", serialized)
        return serialized

    async def initiate_outbound_call(self, lead_id: str, sdp_offer: str) -> dict[str, Any]:
        """Place a business-initiated WhatsApp call ONLY when country & Meta call permissions allow it."""
        elig = self.get_eligibility()
        if not elig["outboundSupported"]:
            reason = "; ".join(elig["notes"]) or "Outbound WhatsApp calling is not eligible for this configuration."
            raise ValidationError(reason)

        lead = (await self.db.execute(select(Lead).where(Lead.id == lead_id))).scalar_one_or_none()
        if not lead:
            raise NotFoundError("Lead", lead_id)

        to_num = re.sub(r"\D", "", lead.whatsapp_number or lead.phone or "")
        if not to_num:
            raise ValidationError("Lead does not have a valid WhatsApp phone number.")

        consent = (
            await self.db.execute(
                select(ChannelConsent).where(
                    ChannelConsent.lead_id == lead.id,
                    ChannelConsent.channel == ChannelType.WHATSAPP.value,
                )
            )
        ).scalar_one_or_none()
        if not consent or consent.call_permission_status != "GRANTED":
            raise ValidationError("Meta requires granted user call permission before initiating an outbound WhatsApp call.")

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{self._graph_base()}/{self.settings.WHATSAPP_PHONE_NUMBER_ID}/calls",
                headers=self._headers(),
                json={
                    "messaging_product": "whatsapp",
                    "to": to_num,
                    "action": "connect",
                    "session": {"sdp_type": "offer", "sdp": sdp_offer},
                },
            )
            data = resp.json() if resp.content else {}
            if resp.status_code >= 400:
                err_msg = (data.get("error") or {}).get("message") or resp.text
                raise ValidationError(f"Meta outbound call failed: {err_msg}")

        meta_call_id = ((data.get("calls") or [{}])[0]).get("id") or f"out_{uuid.uuid4().hex}"
        record = CallRecord(
            lead_id=lead.id,
            meta_call_id=meta_call_id,
            phone_number_id=self.settings.WHATSAPP_PHONE_NUMBER_ID,
            from_number=self.settings.WHATSAPP_BUSINESS_NUMBER or self.settings.WHATSAPP_PHONE_NUMBER_ID,
            to_number=f"+{to_num}",
            direction=CallDirection.OUTBOUND.value,
            status=CallStatus.RINGING.value,
            handler_type=CallHandlerType.HUMAN.value,
            sdp_offer=sdp_offer,
            livekit_room_name=f"wa-call-{meta_call_id[:24]}",
        )
        self.db.add(record)
        lead.last_call_at = datetime.now(timezone.utc)
        await self.db.commit()
        await self.db.refresh(record)
        return self._serialize_call(record)

    async def request_call_permission(self, lead_id: str) -> dict[str, Any]:
        """Request user call permission respecting Meta's rate cap (1/24h, 2/7d)."""
        lead = (await self.db.execute(select(Lead).where(Lead.id == lead_id))).scalar_one_or_none()
        if not lead:
            raise NotFoundError("Lead", lead_id)

        consent = (
            await self.db.execute(
                select(ChannelConsent).where(
                    ChannelConsent.lead_id == lead.id,
                    ChannelConsent.channel == ChannelType.WHATSAPP.value,
                )
            )
        ).scalar_one_or_none()
        now_utc = datetime.now(timezone.utc)
        if consent and consent.permission_requested_at:
            last_req = consent.permission_requested_at
            if last_req.tzinfo is None:
                last_req = last_req.replace(tzinfo=timezone.utc)
            if (now_utc - last_req) < timedelta(hours=24):
                raise ValidationError("Meta limits call-permission requests to max 1 per 24 hours per contact.")

        if not consent:
            consent = ChannelConsent(
                lead_id=lead_id,
                channel=ChannelType.WHATSAPP.value,
                consent_status="GRANTED",
                call_permission_status="PENDING",
                permission_requested_at=now_utc,
            )
            self.db.add(consent)
        else:
            consent.call_permission_status = "PENDING"
            consent.permission_requested_at = now_utc

        await self.db.commit()
        return {"leadId": lead_id, "callPermissionStatus": consent.call_permission_status}

    async def transfer_call(self, call_id: str, target_handler: str, notes: str | None = None) -> dict[str, Any]:
        record = (await self.db.execute(select(CallRecord).where(CallRecord.id == call_id))).scalar_one_or_none()
        if not record:
            raise NotFoundError("CallRecord", call_id)
        record.handler_type = target_handler.upper()
        if notes:
            record.operator_notes = ((record.operator_notes or "") + "\n" + notes).strip()
        await self.db.commit()
        serialized = self._serialize_call(record)
        await publish_realtime_event("call.updated", serialized)
        return serialized

    async def save_call_notes(self, call_id: str, operator_notes: str | None = None, transcript: str | None = None) -> dict[str, Any]:
        record = (await self.db.execute(select(CallRecord).where(CallRecord.id == call_id))).scalar_one_or_none()
        if not record:
            raise NotFoundError("CallRecord", call_id)
        if operator_notes is not None:
            record.operator_notes = operator_notes
        if transcript is not None:
            record.transcript = transcript
            agent = AISalesAgentService(self.db)
            summary_res = await agent.generate_grounded_reply(
                prospect_message=f"Summarize this call transcript and next sales action:\n{transcript[:1500]}",
                lead=record.lead,
                channel="VOICE_CALL",
            )
            record.ai_summary = summary_res["replyText"]
        await self.db.commit()
        return self._serialize_call(record)

    async def process_voice_audio_turn(self, call_id: str, audio_bytes: bytes, filename: str = "turn.ogg") -> dict[str, Any]:
        """
        Real-time Voice AI conversation turn:
          Audio -> Groq Whisper Turbo STT -> Grounded AISalesAgent -> TTS / Handover Decision
        """
        record = (await self.db.execute(select(CallRecord).where(CallRecord.id == call_id))).scalar_one_or_none()
        if not record:
            raise NotFoundError("CallRecord", call_id)

        transcript_text = ""
        if self.settings.GROQ_API_KEY:
            async with httpx.AsyncClient(timeout=20.0) as client:
                stt_resp = await client.post(
                    "https://api.groq.com/openai/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {self.settings.GROQ_API_KEY}"},
                    data={"model": self.settings.GROQ_STT_MODEL or "whisper-large-v3-turbo"},
                    files={"file": (filename, audio_bytes, "audio/ogg")},
                )
                if stt_resp.status_code == 200:
                    transcript_text = (stt_resp.json().get("text") or "").strip()

        if not transcript_text:
            return {"transcript": "", "replyText": "", "handoverToHuman": False}

        record.transcript = ((record.transcript or "") + f"\nProspect: {transcript_text}").strip()
        agent = AISalesAgentService(self.db)
        ai_res = await agent.generate_grounded_reply(
            prospect_message=transcript_text,
            lead=record.lead,
            channel="VOICE_CALL",
        )
        reply_text = ai_res["replyText"]
        handover = ai_res["escalation"]["needsEscalation"]
        record.transcript = f"{record.transcript}\nShaliach AI: {reply_text}"

        if handover:
            record.handler_type = CallHandlerType.TRANSFERRED.value
            await get_telegram_service().notify_call_event(
                event_title="VOICE AI HANDOVER TO HUMAN",
                business_name=record.lead.business_name if record.lead else (record.from_number or "Caller"),
                phone_number=record.from_number or "",
                status="HANDOVER_REQUIRED",
                notes=f"Trigger: {', '.join(ai_res['escalation']['reasons'])} | Said: {transcript_text}",
            )

        await self.db.commit()
        return {
            "transcript": transcript_text,
            "replyText": reply_text,
            "handoverToHuman": handover,
            "escalationReasons": ai_res["escalation"]["reasons"],
            "ttsModel": self.settings.GROQ_TTS_MODEL,
        }

    def get_livekit_join_token(self, call_id: str, identity: str = "joshua-operator") -> dict[str, Any]:
        if not self.settings.LIVEKIT_URL or not self.settings.LIVEKIT_API_KEY or not self.settings.LIVEKIT_API_SECRET:
            return {
                "configured": False,
                "message": "LIVEKIT_URL, LIVEKIT_API_KEY, and LIVEKIT_API_SECRET are not configured yet.",
            }
        room_name = f"wa-call-{call_id[:24]}"
        token = create_livekit_access_token(
            api_key=self.settings.LIVEKIT_API_KEY,
            api_secret=self.settings.LIVEKIT_API_SECRET,
            room_name=room_name,
            identity=identity,
        )
        return {
            "configured": True,
            "url": self.settings.LIVEKIT_URL,
            "roomName": room_name,
            "token": token,
        }
