"""
Shaliach AI — Meta WhatsApp Business Cloud API Service.
Supports:
  - HMAC-SHA256 webhook verification & idempotent ingestion
  - Text, image, audio/voice notes (Ogg/Opus), video, documents, templates, interactive buttons
  - Delivery / read / failed status tracking
  - 24-hour customer service window enforcement & opt-in/STOP consent management
  - Coexistence capability reporting
  - AI Sales Agent drafting / auto-reply & human takeover coordination
"""

from datetime import datetime, timedelta, timezone
import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import tempfile
import uuid
from typing import Any
import httpx
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..enums import AssigneeType, ChannelType, CrmStatus, FollowUpStatus, ValidationStatus
from ..errors import NotFoundError, ValidationError
from ..models.channel_consent import ChannelConsent
from ..models.conversation import Conversation, WhatsAppMessage
from ..models.lead import Lead
from ..models.setting import Setting
from ..models.suppression import SuppressionEntry
from ..storage import StorageService
from .ai_sales_agent import AISalesAgentService
from .follow_up_service import FollowUpService
from .realtime_hub import publish_realtime_event
from .telegram_service import get_telegram_service

logger = logging.getLogger("shaliach.whatsapp")

OPT_OUT_KEYWORDS = {
    "stop", "stop messages", "stop promotions", "unsubscribe", "cancel",
    "opt out", "opt-out", "optout", "quit", "end", "not interested",
}
CONFIRMATION_REPLY_WORDS = {"yes", "yeah", "yep", "sure", "speaking", "i am", "that's me", "thats me", "this is", "correct"}


def normalize_wa_phone(raw: str | None) -> str:
    """Normalize phone numbers to digits-only international format (without leading '+')."""
    digits = re.sub(r"\D", "", raw or "")
    return digits


def verify_meta_signature(app_secret: str, raw_body: bytes, signature_header: str | None) -> bool:
    """Verify Meta X-Hub-Signature-256 ('sha256=<hex>') using constant-time comparison."""
    if not app_secret:
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(
        app_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip())


def clean_mime_type(mime_type: str | None, fallback: str = "application/octet-stream") -> str:
    """Strip parameters like ';codecs=opus' because Meta Cloud API rejects parameterized MIME types."""
    if not mime_type:
        return fallback
    return mime_type.split(";")[0].strip().lower() or fallback


async def convert_audio_to_ogg_opus(file_bytes: bytes, filename: str, mime_type: str) -> tuple[bytes, str, str]:
    """
    Transcode browser audio (webm, mp4, wav, m4a, ogg;codecs=opus) into
    Meta WhatsApp Cloud API-compliant OGG/Opus voice-note format ('audio/ogg').
    Falls back gracefully if ffmpeg is unavailable.
    """
    base_mime = clean_mime_type(mime_type, "audio/ogg")
    ext_in = (filename.rsplit(".", 1)[-1].lower() if "." in filename else "") or (base_mime.split("/")[-1] or "webm")
    in_path = None
    out_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=f".{ext_in}", delete=False) as tf_in:
            tf_in.write(file_bytes)
            in_path = tf_in.name
        out_path = f"{in_path}.ogg"

        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-i", in_path,
            "-vn", "-c:a", "libopus", "-b:a", "24k", "-ar", "48000", "-ac", "1",
            out_path,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(proc.wait(), timeout=20.0)
        if proc.returncode == 0 and os.path.exists(out_path) and os.path.getsize(out_path) > 0:
            with open(out_path, "rb") as f_out:
                ogg_bytes = f_out.read()
            return ogg_bytes, "voice-note.ogg", "audio/ogg"
    except FileNotFoundError:
        logger.warning("ffmpeg not found in container; sending raw audio bytes.")
    except Exception as e:
        logger.warning(f"Audio transcode skipped: {e}")
    finally:
        for p in (in_path, out_path):
            if p and os.path.exists(p):
                try:
                    os.unlink(p)
                except Exception:
                    pass

    return file_bytes, ("voice-note.ogg" if base_mime == "audio/ogg" else filename), base_mime


def is_within_24h_window(wa_window_expires_at: datetime | None, now: datetime | None = None) -> bool:
    if not wa_window_expires_at:
        return False
    ref = now or datetime.now(timezone.utc)
    if wa_window_expires_at.tzinfo is None:
        wa_window_expires_at = wa_window_expires_at.replace(tzinfo=timezone.utc)
    return wa_window_expires_at > ref


class WhatsAppService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.settings = get_settings()
        self.storage = StorageService()

    def get_capabilities(self) -> dict[str, Any]:
        """Report honest Meta Cloud API & Coexistence capability status."""
        configured = bool(self.settings.WHATSAPP_PHONE_NUMBER_ID and self.settings.WHATSAPP_ACCESS_TOKEN)
        coexistence = bool(self.settings.WHATSAPP_COEXISTENCE_MODE)
        calling_enabled = bool(self.settings.WHATSAPP_CALLING_ENABLED) and configured and not coexistence
        return {
            "configured": configured,
            "phoneNumberId": self.settings.WHATSAPP_PHONE_NUMBER_ID or None,
            "wabaId": self.settings.WHATSAPP_WABA_ID or None,
            "countryCode": self.settings.WHATSAPP_COUNTRY_CODE or None,
            "coexistenceMode": coexistence,
            "callingApiSupported": calling_enabled,
            "callingRestrictionNote": (
                "WhatsApp Coexistence is active: Meta disables Cloud API voice calling while sharing a mobile Business App session."
                if coexistence
                else "Cloud-API-only mode enabled. Meta requires Business Verification + 2,000 daily recipient tier for Calling API."
            ),
        }

    def _graph_base(self) -> str:
        ver = self.settings.WHATSAPP_API_VERSION or "v21.0"
        return f"https://graph.facebook.com/{ver}"

    def _auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.settings.WHATSAPP_ACCESS_TOKEN}",
            "Content-Type": "application/json",
        }

    async def _find_or_create_lead_by_wa(self, wa_number: str, profile_name: str | None = None) -> Lead:
        norm = normalize_wa_phone(wa_number)
        if not norm:
            raise ValidationError("Invalid WhatsApp phone number")

        candidates = [norm, f"+{norm}"]
        stmt = select(Lead).where(
            (Lead.whatsapp_number.in_(candidates)) | (Lead.phone.in_(candidates))
        ).limit(1)
        lead = (await self.db.execute(stmt)).scalar_one_or_none()

        if not lead:
            first = profile_name.split()[0] if profile_name else None
            lead = Lead(
                business_name=profile_name or f"WhatsApp +{norm}",
                first_name=first,
                phone=f"+{norm}",
                whatsapp_number=f"+{norm}",
                email=None,
                normalized_email=None,
                source="WHATSAPP_INBOUND",
                validation_status=ValidationStatus.VALID.value,
                crm_status=CrmStatus.REPLIED.value,
            )
            self.db.add(lead)
            await self.db.flush()
        else:
            if not lead.whatsapp_number:
                lead.whatsapp_number = f"+{norm}"
            if profile_name and (not lead.business_name or lead.business_name.startswith("WhatsApp +")):
                lead.business_name = profile_name
            lead.last_reply_at = datetime.now(timezone.utc)
            if lead.crm_status in (CrmStatus.IMPORTED.value, CrmStatus.RESEARCHED.value, CrmStatus.QUALIFIED.value, CrmStatus.CONTACTED.value):
                lead.crm_status = CrmStatus.REPLIED.value

        return lead

    async def _find_or_create_wa_conversation(self, lead: Lead, external_wa_id: str) -> Conversation:
        stmt = (
            select(Conversation)
            .where(Conversation.lead_id == lead.id, Conversation.channel == ChannelType.WHATSAPP.value)
            .limit(1)
        )
        conv = (await self.db.execute(stmt)).scalar_one_or_none()
        if not conv:
            conv = Conversation(
                lead_id=lead.id,
                subject=f"WhatsApp — {lead.business_name or lead.whatsapp_number}",
                channel=ChannelType.WHATSAPP.value,
                assigned_to=AssigneeType.AI.value,
                ai_enabled=True,
                external_thread_id=external_wa_id,
                last_message_at=datetime.now(timezone.utc),
                message_count=0,
            )
            self.db.add(conv)
            await self.db.flush()
        return conv

    async def update_consent(
        self,
        lead_id: str,
        consent_status: str,
        opt_in_source: str = "MANUAL",
        opt_in_note: str | None = None,
    ) -> dict[str, Any]:
        lead = (await self.db.execute(select(Lead).where(Lead.id == lead_id))).scalar_one_or_none()
        if not lead:
            raise NotFoundError("Lead", lead_id)

        consent = (
            await self.db.execute(
                select(ChannelConsent).where(
                    ChannelConsent.lead_id == lead_id,
                    ChannelConsent.channel == ChannelType.WHATSAPP.value,
                )
            )
        ).scalar_one_or_none()

        if not consent:
            consent = ChannelConsent(
                lead_id=lead_id,
                channel=ChannelType.WHATSAPP.value,
                consent_status=consent_status,
                opt_in_source=opt_in_source,
                opt_in_note=opt_in_note,
            )
            self.db.add(consent)
        else:
            consent.consent_status = consent_status
            consent.opt_in_source = opt_in_source
            if opt_in_note is not None:
                consent.opt_in_note = opt_in_note

        await self.db.commit()
        return {
            "leadId": lead_id,
            "channel": ChannelType.WHATSAPP.value,
            "consentStatus": consent.consent_status,
            "optInSource": consent.opt_in_source,
        }

    async def _download_and_mirror_media(self, media_id: str, mime_type: str | None) -> tuple[str | None, str | None, bytes | None]:
        """Fetch WhatsApp media URL from Graph API and store binary in Cloudflare R2 / Redis fallback."""
        if not self.settings.WHATSAPP_ACCESS_TOKEN or not media_id:
            return None, None, None
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                meta_resp = await client.get(
                    f"{self._graph_base()}/{media_id}",
                    headers={"Authorization": f"Bearer {self.settings.WHATSAPP_ACCESS_TOKEN}"},
                )
                if meta_resp.status_code != 200:
                    return None, None, None
                media_url = meta_resp.json().get("url")
                if not media_url:
                    return None, None, None
                bin_resp = await client.get(
                    media_url,
                    headers={"Authorization": f"Bearer {self.settings.WHATSAPP_ACCESS_TOKEN}"},
                )
                if bin_resp.status_code != 200:
                    return None, None, None

                base_mime = clean_mime_type(mime_type)
                ext = base_mime.split("/")[-1].strip() or "bin"
                r2_key = f"whatsapp-media/{uuid.uuid4().hex}.{ext}"
                await asyncio.to_thread(self.storage.upload_file, r2_key, bin_resp.content, base_mime)
                api_base = (self.settings.API_URL or "").rstrip("/")
                return r2_key, f"{api_base}/api/whatsapp/media/{r2_key}", bin_resp.content
        except Exception as e:
            logger.warning(f"Failed to mirror WhatsApp media {media_id}: {e}")
            return None, None, None

    async def _transcribe_inbound_audio(self, audio_bytes: bytes, mime_type: str | None) -> str | None:
        """Transcribe inbound WhatsApp voice notes using Groq Whisper so AI & operator can read them."""
        api_key = getattr(self.settings, "GROQ_API_KEY", "")
        if not api_key or not audio_bytes:
            return None
        base_mime = clean_mime_type(mime_type, "audio/ogg")
        ext = base_mime.split("/")[-1] or "ogg"
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(
                    "https://api.groq.com/openai/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    data={"model": getattr(self.settings, "GROQ_STT_MODEL", "whisper-large-v3-turbo")},
                    files={"file": (f"voice.{ext}", audio_bytes, base_mime)},
                )
                if resp.status_code == 200:
                    text = (resp.json().get("text") or "").strip()
                    return text or None
        except Exception as e:
            logger.warning(f"Inbound voice note transcription failed: {e}")
        return None

    async def process_whatsapp_webhook(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Idempotently process Meta WhatsApp Cloud API messages, status updates, and calling webhooks."""
        processed_msgs = 0
        processed_statuses = 0
        processed_calls = 0

        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                field = change.get("field")
                value = change.get("value") or {}
                metadata = value.get("metadata") or {}

                # 1. Calling API events
                if field == "calls" or value.get("calls"):
                    from .calling_service import CallingService
                    calling = CallingService(self.db)
                    for call_evt in value.get("calls", []):
                        await calling.handle_call_webhook(call_evt, metadata)
                        processed_calls += 1

                # 2. Message Delivery / Read / Failed Status Updates
                for st in value.get("statuses", []):
                    wa_msg_id = st.get("id")
                    new_status = (st.get("status") or "").lower()
                    if not wa_msg_id or not new_status:
                        continue
                    msg_row = (
                        await self.db.execute(
                            select(WhatsAppMessage).where(WhatsAppMessage.wa_message_id == wa_msg_id)
                        )
                    ).scalar_one_or_none()
                    if msg_row:
                        msg_row.status = new_status
                        msg_row.status_updated_at = datetime.now(timezone.utc)
                        errs = st.get("errors") or []
                        if errs:
                            msg_row.error_code = str(errs[0].get("code", ""))
                            msg_row.error_message = str(errs[0].get("title") or errs[0].get("message") or "")
                        await self.db.commit()
                        processed_statuses += 1
                        await publish_realtime_event(
                            "whatsapp.status",
                            {
                                "conversationId": msg_row.conversation_id,
                                "messageId": msg_row.id,
                                "waMessageId": wa_msg_id,
                                "status": new_status,
                            },
                        )

                # 3. Incoming User Messages
                contacts_map = {
                    normalize_wa_phone(c.get("wa_id")): (c.get("profile") or {}).get("name")
                    for c in value.get("contacts", [])
                }

                for msg in value.get("messages", []):
                    wa_id = msg.get("id")
                    if wa_id:
                        dup = (
                            await self.db.execute(
                                select(WhatsAppMessage.id).where(WhatsAppMessage.wa_message_id == wa_id).limit(1)
                            )
                        ).scalar_one_or_none()
                        if dup:
                            continue

                    sender_num = normalize_wa_phone(msg.get("from"))
                    profile_name = contacts_map.get(sender_num)
                    msg_type = msg.get("type", "text")

                    lead = await self._find_or_create_lead_by_wa(sender_num, profile_name)
                    conv = await self._find_or_create_wa_conversation(lead, sender_num)

                    # Opening 24-hour customer service window + recording implicit user-initiated consent
                    now_utc = datetime.now(timezone.utc)
                    conv.wa_window_expires_at = now_utc + timedelta(hours=24)
                    conv.last_message_at = now_utc
                    conv.message_count = (conv.message_count or 0) + 1
                    conv.unread_count = (conv.unread_count or 0) + 1

                    text_body = ""
                    media_id = None
                    media_mime = None
                    media_filename = None
                    interactive_payload = None

                    if msg_type == "text":
                        text_body = (msg.get("text") or {}).get("body", "")
                    elif msg_type == "interactive":
                        interactive_payload = msg.get("interactive") or {}
                        btn = interactive_payload.get("button_reply") or interactive_payload.get("list_reply") or {}
                        text_body = btn.get("title") or btn.get("id") or "[Interactive Reply]"
                    elif msg_type == "button":
                        text_body = (msg.get("button") or {}).get("text") or "[Template Button]"
                    elif msg_type == "location":
                        loc_obj = msg.get("location") or {}
                        lat = loc_obj.get("latitude")
                        lng = loc_obj.get("longitude")
                        loc_name = loc_obj.get("name") or loc_obj.get("address") or "Shared Location"
                        text_body = f"📍 {loc_name}" + (f" ({lat}, {lng})" if lat is not None and lng is not None else "")
                        interactive_payload = {"location": loc_obj}
                    elif msg_type == "contacts":
                        shared_contacts = msg.get("contacts") or []
                        formatted_contacts = []
                        for sc in shared_contacts:
                            cname = ((sc.get("name") or {}).get("formatted_name")) or "Contact"
                            phones = [p.get("phone") for p in (sc.get("phones") or []) if p.get("phone")]
                            formatted_contacts.append({"name": cname, "phones": phones})
                        names_str = ", ".join(
                            f"{fc['name']} ({fc['phones'][0]})" if fc["phones"] else fc["name"]
                            for fc in formatted_contacts
                        )
                        text_body = f"👤 Shared contact: {names_str or 'Contact Card'}"
                        interactive_payload = {"contacts": formatted_contacts}
                    elif msg_type == "reaction":
                        react_obj = msg.get("reaction") or {}
                        emoji = react_obj.get("emoji") or ""
                        target_wa_id = react_obj.get("message_id")
                        if target_wa_id:
                            target_msg = (
                                await self.db.execute(
                                    select(WhatsAppMessage).where(WhatsAppMessage.wa_message_id == target_wa_id)
                                )
                            ).scalar_one_or_none()
                            if target_msg:
                                payload_copy = dict(target_msg.interactive_payload or {})
                                payload_copy["reaction"] = emoji or None
                                target_msg.interactive_payload = payload_copy
                                await self.db.commit()
                                await publish_realtime_event(
                                    "whatsapp.reaction",
                                    {"conversationId": conv.id, "messageId": target_msg.id, "reaction": emoji},
                                )
                        processed_msgs += 1
                        continue
                    elif msg_type in ("image", "audio", "voice", "video", "document", "sticker"):
                        media_obj = msg.get(msg_type) or {}
                        media_id = media_obj.get("id")
                        media_mime = media_obj.get("mime_type")
                        media_filename = media_obj.get("filename")
                        text_body = media_obj.get("caption") or ("" if msg_type in ("image", "voice", "sticker") else f"[{msg_type.title()}]")
                    else:
                        text_body = f"[{msg_type}]"

                    r2_key, media_url, raw_media_bytes = (None, None, None)
                    if media_id:
                        r2_key, media_url, raw_media_bytes = await self._download_and_mirror_media(media_id, media_mime)

                    is_voice_note = msg_type == "voice" or (msg_type == "audio" and bool((msg.get("audio") or {}).get("voice")))
                    transcript_text = None
                    if is_voice_note and raw_media_bytes:
                        transcript_text = await self._transcribe_inbound_audio(raw_media_bytes, media_mime)
                        if transcript_text:
                            text_body = f"🎙️ \"{transcript_text}\""

                    wa_row = WhatsAppMessage(
                        conversation_id=conv.id,
                        lead_id=lead.id,
                        wa_message_id=wa_id,
                        direction="INBOUND",
                        message_type="voice" if is_voice_note else msg_type,
                        from_number=f"+{sender_num}",
                        to_number=metadata.get("display_phone_number"),
                        text_body=text_body,
                        media_id=media_id,
                        media_r2_key=r2_key,
                        media_url=media_url,
                        media_mime_type=clean_mime_type(media_mime) if media_mime else None,
                        media_filename=media_filename,
                        interactive_payload=interactive_payload,
                        status="delivered",
                        sent_by="PROSPECT",
                        reply_to_wa_message_id=(msg.get("context") or {}).get("id"),
                    )
                    self.db.add(wa_row)
                    await self.db.commit()
                    processed_msgs += 1

                    # Broadcast immediately to Inbox UI before AI reply latency
                    await publish_realtime_event(
                        "whatsapp.message",
                        {
                            "conversationId": conv.id,
                            "leadId": lead.id,
                            "messageId": wa_row.id,
                            "direction": "INBOUND",
                            "textBody": text_body,
                        },
                    )

                    # Cancel any queued follow-ups immediately
                    fup = FollowUpService(self.db)
                    lower_clean = (transcript_text or text_body).lower().strip()

                    if lower_clean in OPT_OUT_KEYWORDS or "stop messaging" in lower_clean:
                        await self.update_consent(lead.id, "REVOKED", "WHATSAPP_STOP", text_body)
                        lead.validation_status = ValidationStatus.SUPPRESSED.value
                        lead.crm_status = CrmStatus.SUPPRESSED.value
                        if lead.normalized_email:
                            exists_s = (
                                await self.db.execute(
                                    select(SuppressionEntry.id).where(SuppressionEntry.normalized_email == lead.normalized_email)
                                )
                            ).scalar_one_or_none()
                            if not exists_s:
                                self.db.add(
                                    SuppressionEntry(
                                        normalized_email=lead.normalized_email,
                                        reason="WHATSAPP_STOP",
                                        source="WHATSAPP_OPT_OUT",
                                    )
                                )
                        await self.db.commit()
                        await fup.cancel_pending_for_lead(lead.id, FollowUpStatus.CANCELLED_OPT_OUT.value, "Prospect sent STOP on WhatsApp")
                    else:
                        await self.update_consent(lead.id, "GRANTED", "USER_INITIATED_CHAT", "Customer messaged on WhatsApp")
                        await fup.cancel_pending_for_lead(lead.id, FollowUpStatus.CANCELLED_REPLY.value, "Prospect replied on WhatsApp")

                        # Capture email address if shared by prospect in WhatsApp chat
                        email_match = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", prompt_input_raw := (transcript_text or text_body))
                        if email_match and not lead.email:
                            shared_email = email_match.group(0).strip()
                            lead.email = shared_email
                            lead.normalized_email = shared_email.lower()

                        # Run AI Sales Agent if AI is enabled on conversation
                        if conv.ai_enabled and conv.assigned_to == AssigneeType.AI.value:
                            recent_rows = (
                                await self.db.execute(
                                    select(WhatsAppMessage)
                                    .where(WhatsAppMessage.conversation_id == conv.id)
                                    .order_by(desc(WhatsAppMessage.created_at))
                                    .limit(12)
                                )
                            ).scalars().all()
                            thread_history = [
                                {
                                    "role": "assistant" if r.direction == "OUTBOUND" else "user",
                                    "content": r.text_body or f"[{r.message_type}]",
                                }
                                for r in reversed(recent_rows)
                                if r.id != wa_row.id
                            ]

                            prompt_input = prompt_input_raw
                            prev_outbound = next((h["content"].lower() for h in reversed(thread_history) if h["role"] == "assistant"), "")
                            asked_ownership = any(k in prev_outbound for k in ("are you the owner", "right person", "curious", "speaking with"))
                            is_conf = (
                                len(thread_history) <= 2
                                and asked_ownership
                                and any(w in lower_clean for w in CONFIRMATION_REPLY_WORDS)
                                and len(lower_clean) < 40
                            )
                            agent = AISalesAgentService(self.db)
                            ai_res = await agent.generate_grounded_reply(
                                prospect_message=prompt_input,
                                lead=lead,
                                channel="WHATSAPP",
                                thread_history=thread_history,
                                is_confirmation_step=is_conf,
                            )
                            wa_row.classification = ai_res["intent"]

                            # Advance CRM stage sensibly when AI detects commercial progression
                            proposed = str(ai_res.get("proposedStage") or "").upper()
                            if proposed in (CrmStatus.INTERESTED.value, CrmStatus.QUALIFIED.value, CrmStatus.NEGOTIATION.value, CrmStatus.MEETING_REQUESTED.value):
                                if lead.crm_status not in (CrmStatus.WON.value, CrmStatus.LOST.value, CrmStatus.PROPOSAL_SENT.value):
                                    lead.crm_status = proposed

                            auto_row = (
                                await self.db.execute(select(Setting).where(Setting.key == "ai_auto_reply_enabled"))
                            ).scalar_one_or_none()
                            auto_reply_on = bool(auto_row and str(auto_row.value).lower() == "true") and self.get_capabilities()["configured"]

                            if ai_res["escalation"]["needsEscalation"]:
                                conv.assigned_to = AssigneeType.HUMAN.value
                                conv.ai_enabled = False
                                conv.ai_paused_reason = ai_res["escalation"]["primaryReason"]
                                await self.db.commit()
                                if auto_reply_on and ai_res.get("replyText"):
                                    await self.send_text_message(conv.id, ai_res["replyText"], sent_by="AI")
                                await get_telegram_service().notify_escalation(
                                    business_name=lead.business_name or sender_num,
                                    contact=f"+{sender_num}",
                                    channel="WHATSAPP",
                                    reasons=ai_res["escalation"]["reasons"],
                                    prospect_message=prompt_input,
                                    suggested_reply=ai_res["replyText"],
                                )
                            else:
                                if auto_reply_on and ai_res.get("replyText"):
                                    await self.send_text_message(conv.id, ai_res["replyText"], sent_by="AI")
                                else:
                                    await self.db.commit()

                # 4. Coexistence Mobile App Echoes (messages sent from business phone)
                for echo in value.get("message_echoes", []) + value.get("smb_message_echoes", []):
                    wa_id = echo.get("id")
                    if wa_id:
                        dup = (
                            await self.db.execute(
                                select(WhatsAppMessage.id).where(WhatsAppMessage.wa_message_id == wa_id).limit(1)
                            )
                        ).scalar_one_or_none()
                        if dup:
                            continue
                    to_num = normalize_wa_phone(echo.get("to"))
                    if not to_num:
                        continue
                    lead = await self._find_or_create_lead_by_wa(to_num, None)
                    conv = await self._find_or_create_wa_conversation(lead, to_num)
                    echo_type = echo.get("type", "text")
                    echo_body = (echo.get("text") or {}).get("body", "") if echo_type == "text" else f"[{echo_type.title()}]"
                    now_utc = datetime.now(timezone.utc)
                    conv.last_message_at = now_utc
                    conv.message_count = (conv.message_count or 0) + 1
                    echo_row = WhatsAppMessage(
                        conversation_id=conv.id,
                        lead_id=lead.id,
                        wa_message_id=wa_id,
                        direction="OUTBOUND",
                        message_type=echo_type,
                        from_number=self.settings.WHATSAPP_BUSINESS_NUMBER or metadata.get("display_phone_number"),
                        to_number=f"+{to_num}",
                        text_body=echo_body,
                        status="sent",
                        sent_by="MOBILE_APP",
                    )
                    self.db.add(echo_row)
                    await self.db.commit()
                    processed_msgs += 1
                    await publish_realtime_event(
                        "whatsapp.message",
                        {"conversationId": conv.id, "messageId": echo_row.id, "direction": "OUTBOUND"},
                    )

        return {
            "success": True,
            "processedMessages": processed_msgs,
            "processedStatuses": processed_statuses,
            "processedCalls": processed_calls,
        }

    async def _ensure_send_allowed(self, conv: Conversation, lead: Lead, require_window: bool = True) -> str:
        if not self.settings.WHATSAPP_PHONE_NUMBER_ID or not self.settings.WHATSAPP_ACCESS_TOKEN:
            raise ValidationError("WhatsApp Cloud API credentials are not configured in environment settings.")

        if lead.validation_status == ValidationStatus.SUPPRESSED.value or lead.crm_status == CrmStatus.SUPPRESSED.value:
            raise ValidationError("Cannot message suppressed contact.")

        consent = (
            await self.db.execute(
                select(ChannelConsent).where(
                    ChannelConsent.lead_id == lead.id,
                    ChannelConsent.channel == ChannelType.WHATSAPP.value,
                )
            )
        ).scalar_one_or_none()
        if consent and consent.consent_status == "REVOKED":
            raise ValidationError("Contact opted out / revoked WhatsApp consent.")

        if require_window and not is_within_24h_window(conv.wa_window_expires_at):
            raise ValidationError(
                "Outside Meta 24-hour customer service window. Use an approved WhatsApp Template message instead."
            )

        to_num = normalize_wa_phone(lead.whatsapp_number or lead.phone)
        if not to_num:
            raise ValidationError("Lead does not have a valid WhatsApp phone number.")
        return to_num

    async def send_text_message(
        self,
        conversation_id: str,
        text_body: str,
        sent_by: str = "HUMAN",
        reply_to_wa_message_id: str | None = None,
    ) -> dict[str, Any]:
        conv = (await self.db.execute(select(Conversation).where(Conversation.id == conversation_id))).scalar_one_or_none()
        if not conv:
            raise NotFoundError("Conversation", conversation_id)
        lead = (await self.db.execute(select(Lead).where(Lead.id == conv.lead_id))).scalar_one_or_none()
        if not lead:
            raise NotFoundError("Lead", conv.lead_id)

        to_num = await self._ensure_send_allowed(conv, lead, require_window=True)

        payload: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_num,
            "type": "text",
            "text": {"preview_url": True, "body": text_body},
        }
        if reply_to_wa_message_id:
            payload["context"] = {"message_id": reply_to_wa_message_id}

        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                f"{self._graph_base()}/{self.settings.WHATSAPP_PHONE_NUMBER_ID}/messages",
                headers=self._auth_headers(),
                json=payload,
            )
            data = resp.json() if resp.content else {}
            if resp.status_code >= 400:
                err_msg = (data.get("error") or {}).get("message") or resp.text
                await get_telegram_service().notify_integration_failure("WhatsApp Send", err_msg)
                raise ValidationError(f"Meta WhatsApp API error: {err_msg}")

        wa_msg_id = ((data.get("messages") or [{}])[0]).get("id")
        msg_row = WhatsAppMessage(
            conversation_id=conv.id,
            lead_id=lead.id,
            wa_message_id=wa_msg_id,
            direction="OUTBOUND",
            message_type="text",
            from_number=self.settings.WHATSAPP_BUSINESS_NUMBER or self.settings.WHATSAPP_PHONE_NUMBER_ID,
            to_number=f"+{to_num}",
            text_body=text_body,
            status="sent",
            sent_by=sent_by,
            reply_to_wa_message_id=reply_to_wa_message_id,
        )
        self.db.add(msg_row)
        conv.last_message_at = datetime.now(timezone.utc)
        conv.message_count = (conv.message_count or 0) + 1
        conv.unread_count = 0
        await self.db.commit()

        await publish_realtime_event("whatsapp.message", {"conversationId": conv.id, "messageId": msg_row.id, "direction": "OUTBOUND"})
        return {"success": True, "messageId": msg_row.id, "waMessageId": wa_msg_id}

    async def start_whatsapp_chat(
        self,
        lead_id: str | None = None,
        phone_number: str | None = None,
        business_name: str | None = None,
    ) -> dict[str, Any]:
        """Locate or create a WhatsApp conversation for an existing lead or phone number."""
        lead = None
        if lead_id:
            lead = (await self.db.execute(select(Lead).where(Lead.id == lead_id))).scalar_one_or_none()
            if not lead:
                raise NotFoundError("Lead", lead_id)
            norm = normalize_wa_phone(lead.whatsapp_number or lead.phone or phone_number)
            if not norm:
                raise ValidationError("Selected lead has no WhatsApp/phone number.")
            if not lead.whatsapp_number:
                lead.whatsapp_number = f"+{norm}"
        else:
            norm = normalize_wa_phone(phone_number)
            if not norm:
                raise ValidationError("Enter a valid international WhatsApp number (e.g. +2348012345678).")
            lead = await self._find_or_create_lead_by_wa(norm, business_name)

        conv = await self._find_or_create_wa_conversation(lead, norm)
        await self.db.commit()
        return {"conversationId": conv.id, "leadId": lead.id}

    async def send_media_message(
        self,
        conversation_id: str,
        media_type: str,
        file_bytes: bytes,
        filename: str,
        mime_type: str,
        caption: str | None = None,
        sent_by: str = "HUMAN",
        reply_to_wa_message_id: str | None = None,
    ) -> dict[str, Any]:
        """Upload image/audio/voice-note/document to Meta Cloud API + R2 in parallel and send."""
        conv = (await self.db.execute(select(Conversation).where(Conversation.id == conversation_id))).scalar_one_or_none()
        if not conv:
            raise NotFoundError("Conversation", conversation_id)
        lead = (await self.db.execute(select(Lead).where(Lead.id == conv.lead_id))).scalar_one_or_none()
        if not lead:
            raise NotFoundError("Lead", conv.lead_id)

        to_num = await self._ensure_send_allowed(conv, lead, require_window=True)
        meta_type = "audio" if media_type == "voice" else media_type

        if media_type == "voice":
            file_bytes, filename, clean_mime = await convert_audio_to_ogg_opus(file_bytes, filename, mime_type)
        else:
            clean_mime = clean_mime_type(mime_type)

        r2_key = f"whatsapp-media/{uuid.uuid4().hex}-{re.sub(r'[^A-Za-z0-9._-]', '_', filename)}"
        r2_task = asyncio.create_task(asyncio.to_thread(self.storage.upload_file, r2_key, file_bytes, clean_mime))

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                up_resp = await client.post(
                    f"{self._graph_base()}/{self.settings.WHATSAPP_PHONE_NUMBER_ID}/media",
                    headers={"Authorization": f"Bearer {self.settings.WHATSAPP_ACCESS_TOKEN}"},
                    data={"messaging_product": "whatsapp"},
                    files={"file": (filename, file_bytes, clean_mime)},
                )
                up_data = up_resp.json() if up_resp.content else {}
                if up_resp.status_code >= 400 or not up_data.get("id"):
                    err_msg = (up_data.get("error") or {}).get("message") or up_resp.text
                    raise ValidationError(f"Meta Media Upload failed: {err_msg}")
                media_id = up_data["id"]

                media_body: dict[str, Any] = {"id": media_id}
                if caption and meta_type in ("image", "video", "document"):
                    media_body["caption"] = caption
                if meta_type == "document":
                    media_body["filename"] = filename
                if media_type == "voice":
                    media_body["voice"] = True

                send_payload: dict[str, Any] = {
                    "messaging_product": "whatsapp",
                    "recipient_type": "individual",
                    "to": to_num,
                    "type": meta_type,
                    meta_type: media_body,
                }
                if reply_to_wa_message_id:
                    send_payload["context"] = {"message_id": reply_to_wa_message_id}

                send_resp = await client.post(
                    f"{self._graph_base()}/{self.settings.WHATSAPP_PHONE_NUMBER_ID}/messages",
                    headers=self._auth_headers(),
                    json=send_payload,
                )
                send_data = send_resp.json() if send_resp.content else {}
                if send_resp.status_code >= 400:
                    err_msg = (send_data.get("error") or {}).get("message") or send_resp.text
                    raise ValidationError(f"Meta Media Send failed: {err_msg}")

            await r2_task
        except Exception:
            if not r2_task.done():
                r2_task.cancel()
            raise

        api_base = (self.settings.API_URL or "").rstrip("/")
        wa_msg_id = ((send_data.get("messages") or [{}])[0]).get("id")

        row = WhatsAppMessage(
            conversation_id=conv.id,
            lead_id=lead.id,
            wa_message_id=wa_msg_id,
            direction="OUTBOUND",
            message_type=media_type,
            from_number=self.settings.WHATSAPP_BUSINESS_NUMBER or self.settings.WHATSAPP_PHONE_NUMBER_ID,
            to_number=f"+{to_num}",
            text_body=caption or ("" if media_type in ("image", "voice") else f"[{media_type.title()}: {filename}]"),
            media_id=media_id,
            media_r2_key=r2_key,
            media_url=f"{api_base}/api/whatsapp/media/{r2_key}",
            media_mime_type=clean_mime,
            media_filename=filename,
            status="sent",
            sent_by=sent_by,
            reply_to_wa_message_id=reply_to_wa_message_id,
        )
        self.db.add(row)
        conv.last_message_at = datetime.now(timezone.utc)
        conv.message_count = (conv.message_count or 0) + 1
        conv.unread_count = 0
        await self.db.commit()

        await publish_realtime_event("whatsapp.message", {"conversationId": conv.id, "messageId": row.id, "direction": "OUTBOUND"})
        return {"success": True, "messageId": row.id, "waMessageId": wa_msg_id, "mediaUrl": row.media_url}

    async def send_template_message(
        self,
        lead_id: str,
        template_name: str,
        language_code: str = "en_US",
        components: list[dict] | None = None,
        conversation_id: str | None = None,
        preview_text: str | None = None,
        require_consent: bool = True,
    ) -> dict[str, Any]:
        """Send an approved Meta template message (allowed outside 24h window)."""
        lead = (await self.db.execute(select(Lead).where(Lead.id == lead_id))).scalar_one_or_none()
        if not lead:
            raise NotFoundError("Lead", lead_id)

        consent = (
            await self.db.execute(
                select(ChannelConsent).where(
                    ChannelConsent.lead_id == lead_id,
                    ChannelConsent.channel == ChannelType.WHATSAPP.value,
                )
            )
        ).scalar_one_or_none()
        if consent and consent.consent_status == "REVOKED":
            raise ValidationError("Contact opted out / revoked WhatsApp consent.")
        if require_consent and (not consent or consent.consent_status != "GRANTED"):
            raise ValidationError(
                "WhatsApp opt-in consent (GRANTED) must be recorded before sending a business-initiated template message."
            )

        to_num = normalize_wa_phone(lead.whatsapp_number or lead.phone)
        if not to_num:
            raise ValidationError("Lead has no valid WhatsApp phone number.")
        conv = (
            (await self.db.execute(select(Conversation).where(Conversation.id == conversation_id))).scalar_one_or_none()
            if conversation_id
            else await self._find_or_create_wa_conversation(lead, to_num)
        )
        await self._ensure_send_allowed(conv, lead, require_window=False)

        # Auto-resolve exact approved language code and template body variables when not provided (e.g. manual Inbox sends)
        resolved_lang = language_code
        resolved_components = components
        resolved_preview = preview_text
        if not resolved_components or not resolved_preview:
            try:
                templates = await self.list_templates()
                tpl_obj = next(
                    (t for t in templates if t.get("name") == template_name and (t.get("status") or "").upper() == "APPROVED"),
                    None,
                )
                if tpl_obj:
                    resolved_lang = tpl_obj.get("language") or resolved_lang
                    body_text = ""
                    for comp in tpl_obj.get("components") or []:
                        if (comp.get("type") or "").upper() == "BODY":
                            body_text = comp.get("text") or ""
                            break
                    clean_biz = (lead.business_name or "your business").strip()
                    if not resolved_components and body_text:
                        named_vars = re.findall(r"\{\{([a-zA-Z_][a-zA-Z0-9_]*)\}\}", body_text)
                        num_vars = re.findall(r"\{\{(\d+)\}\}", body_text)
                        if named_vars:
                            resolved_components = [
                                {"type": "body", "parameters": [{"type": "text", "parameter_name": v, "text": clean_biz} for v in named_vars]}
                            ]
                            resolved_preview = resolved_preview or re.sub(r"\{\{[a-zA-Z_][a-zA-Z0-9_]*\}\}", clean_biz, body_text)
                        elif num_vars:
                            resolved_components = [
                                {"type": "body", "parameters": [{"type": "text", "text": clean_biz} for _ in num_vars]}
                            ]
                            resolved_preview = resolved_preview or re.sub(r"\{\{\d+\}\}", clean_biz, body_text)
                        else:
                            resolved_preview = resolved_preview or body_text
            except Exception as e:
                logger.warning(f"Template auto-resolve skipped for {template_name}: {e}")

        tpl_payload: dict[str, Any] = {"name": template_name, "language": {"code": resolved_lang}}
        if resolved_components:
            tpl_payload["components"] = resolved_components

        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                f"{self._graph_base()}/{self.settings.WHATSAPP_PHONE_NUMBER_ID}/messages",
                headers=self._auth_headers(),
                json={
                    "messaging_product": "whatsapp",
                    "to": to_num,
                    "type": "template",
                    "template": tpl_payload,
                },
            )
            data = resp.json() if resp.content else {}
            if resp.status_code >= 400:
                err_msg = (data.get("error") or {}).get("message") or resp.text
                raise ValidationError(f"Meta Template Send failed: {err_msg}")

        wa_msg_id = ((data.get("messages") or [{}])[0]).get("id")
        row = WhatsAppMessage(
            conversation_id=conv.id,
            lead_id=lead.id,
            wa_message_id=wa_msg_id,
            direction="OUTBOUND",
            message_type="template",
            from_number=self.settings.WHATSAPP_BUSINESS_NUMBER or self.settings.WHATSAPP_PHONE_NUMBER_ID,
            to_number=f"+{to_num}",
            text_body=resolved_preview or f"[Template: {template_name}]",
            template_name=template_name,
            status="sent",
            sent_by="HUMAN",
        )
        self.db.add(row)
        conv.last_message_at = datetime.now(timezone.utc)
        conv.message_count = (conv.message_count or 0) + 1
        await self.db.commit()
        return {"success": True, "conversationId": conv.id, "messageId": row.id, "waMessageId": wa_msg_id}

    async def send_interactive_buttons(
        self,
        conversation_id: str,
        body_text: str,
        buttons: list[dict[str, str]],
    ) -> dict[str, Any]:
        conv = (await self.db.execute(select(Conversation).where(Conversation.id == conversation_id))).scalar_one_or_none()
        if not conv:
            raise NotFoundError("Conversation", conversation_id)
        lead = (await self.db.execute(select(Lead).where(Lead.id == conv.lead_id))).scalar_one_or_none()
        if not lead:
            raise NotFoundError("Lead", conv.lead_id)

        to_num = await self._ensure_send_allowed(conv, lead, require_window=True)
        interactive_obj = {
            "type": "button",
            "body": {"text": body_text},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": b["id"][:256], "title": b["title"][:20]}}
                    for b in buttons[:3]
                ]
            },
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                f"{self._graph_base()}/{self.settings.WHATSAPP_PHONE_NUMBER_ID}/messages",
                headers=self._auth_headers(),
                json={
                    "messaging_product": "whatsapp",
                    "to": to_num,
                    "type": "interactive",
                    "interactive": interactive_obj,
                },
            )
            data = resp.json() if resp.content else {}
            if resp.status_code >= 400:
                err_msg = (data.get("error") or {}).get("message") or resp.text
                raise ValidationError(f"Interactive send failed: {err_msg}")

        wa_msg_id = ((data.get("messages") or [{}])[0]).get("id")
        row = WhatsAppMessage(
            conversation_id=conv.id,
            lead_id=lead.id,
            wa_message_id=wa_msg_id,
            direction="OUTBOUND",
            message_type="interactive",
            to_number=f"+{to_num}",
            text_body=body_text,
            interactive_payload=interactive_obj,
            status="sent",
            sent_by="HUMAN",
        )
        self.db.add(row)
        conv.last_message_at = datetime.now(timezone.utc)
        conv.message_count = (conv.message_count or 0) + 1
        await self.db.commit()
        return {"success": True, "messageId": row.id, "waMessageId": wa_msg_id}

    async def send_reaction(
        self,
        conversation_id: str,
        target_wa_message_id: str,
        emoji: str,
    ) -> dict[str, Any]:
        """React to a customer WhatsApp message with an emoji (or empty string to remove)."""
        conv = (await self.db.execute(select(Conversation).where(Conversation.id == conversation_id))).scalar_one_or_none()
        if not conv:
            raise NotFoundError("Conversation", conversation_id)
        lead = (await self.db.execute(select(Lead).where(Lead.id == conv.lead_id))).scalar_one_or_none()
        if not lead:
            raise NotFoundError("Lead", conv.lead_id)

        to_num = await self._ensure_send_allowed(conv, lead, require_window=True)
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{self._graph_base()}/{self.settings.WHATSAPP_PHONE_NUMBER_ID}/messages",
                headers=self._auth_headers(),
                json={
                    "messaging_product": "whatsapp",
                    "recipient_type": "individual",
                    "to": to_num,
                    "type": "reaction",
                    "reaction": {"message_id": target_wa_message_id, "emoji": emoji},
                },
            )
            data = resp.json() if resp.content else {}
            if resp.status_code >= 400:
                err_msg = (data.get("error") or {}).get("message") or resp.text
                raise ValidationError(f"WhatsApp reaction failed: {err_msg}")

        target_msg = (
            await self.db.execute(
                select(WhatsAppMessage).where(WhatsAppMessage.wa_message_id == target_wa_message_id)
            )
        ).scalar_one_or_none()
        if target_msg:
            payload_copy = dict(target_msg.interactive_payload or {})
            payload_copy["operatorReaction"] = emoji or None
            target_msg.interactive_payload = payload_copy
            await self.db.commit()

        return {"success": True, "emoji": emoji}

    async def get_phone_quality_rating(self) -> str:
        """Query Meta Graph API for the registered phone number's current quality_rating (GREEN/YELLOW/RED)."""
        if not self.settings.WHATSAPP_PHONE_NUMBER_ID or not self.settings.WHATSAPP_ACCESS_TOKEN:
            return "UNKNOWN"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    f"{self._graph_base()}/{self.settings.WHATSAPP_PHONE_NUMBER_ID}",
                    headers={"Authorization": f"Bearer {self.settings.WHATSAPP_ACCESS_TOKEN}"},
                    params={"fields": "quality_rating"},
                )
                if resp.status_code == 200:
                    return str(resp.json().get("quality_rating") or "UNKNOWN").upper()
        except Exception as e:
            logger.warning(f"Failed fetching Meta phone quality_rating: {e}")
        return "UNKNOWN"

    async def list_templates(self) -> list[dict[str, Any]]:
        if not self.settings.WHATSAPP_WABA_ID or not self.settings.WHATSAPP_ACCESS_TOKEN:
            return []
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{self._graph_base()}/{self.settings.WHATSAPP_WABA_ID}/message_templates",
                    headers={"Authorization": f"Bearer {self.settings.WHATSAPP_ACCESS_TOKEN}"},
                    params={"limit": 50},
                )
                if resp.status_code == 200:
                    return resp.json().get("data", [])
        except Exception as e:
            logger.warning(f"Failed fetching Meta templates: {e}")
        return []
