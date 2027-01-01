"""Meta WhatsApp Cloud API Router (Webhooks, Messaging, Media, Templates, Consents)."""

import asyncio
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..database import get_db
from ..dependencies import get_current_user
from ..models.user import User
from ..services.whatsapp_service import WhatsAppService, verify_meta_signature
from ..storage import StorageService, get_storage

router = APIRouter(prefix="/api/whatsapp", tags=["WhatsApp"])


class SendWhatsAppTextSchema(BaseModel):
    conversationId: str = Field(min_length=1)
    text: str = Field(min_length=1)
    replyToWaMessageId: str | None = None


class SendWhatsAppTemplateSchema(BaseModel):
    leadId: str = Field(min_length=1)
    templateName: str = Field(min_length=1)
    languageCode: str = "en_US"
    components: list[dict] | None = None
    conversationId: str | None = None


class SendInteractiveSchema(BaseModel):
    conversationId: str = Field(min_length=1)
    bodyText: str = Field(min_length=1)
    buttons: list[dict[str, str]] = Field(min_length=1, max_length=3)


class UpdateConsentSchema(BaseModel):
    leadId: str = Field(min_length=1)
    consentStatus: str = Field(pattern="^(GRANTED|REVOKED|NOT_COLLECTED)$")
    optInSource: str = "MANUAL"
    optInNote: str | None = None


class StartWhatsAppChatSchema(BaseModel):
    leadId: str | None = None
    phoneNumber: str | None = None
    businessName: str | None = None


class SendReactionSchema(BaseModel):
    conversationId: str = Field(min_length=1)
    targetWaMessageId: str = Field(min_length=1)
    emoji: str = ""


@router.get("/webhook")
async def verify_whatsapp_webhook(
    hub_mode: str | None = Query(default=None, alias="hub.mode"),
    hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
):
    """Meta Cloud API webhook verification handshake."""
    settings = get_settings()
    if hub_mode == "subscribe" and hub_verify_token == settings.WHATSAPP_VERIFY_TOKEN:
        return Response(content=hub_challenge or "", media_type="text/plain")
    raise HTTPException(status_code=403, detail="Invalid Meta verify token")


@router.post("/webhook")
async def receive_whatsapp_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Receive Meta WhatsApp messages, delivery statuses, and calling webhooks."""
    settings = get_settings()
    raw_body = await request.body()
    sig = request.headers.get("x-hub-signature-256")

    if settings.WHATSAPP_APP_SECRET and settings.is_production:
        if not verify_meta_signature(settings.WHATSAPP_APP_SECRET, raw_body, sig):
            raise HTTPException(status_code=403, detail="Invalid Meta X-Hub-Signature-256")

    payload = await request.json() if raw_body else {}
    service = WhatsAppService(db)
    return await service.process_whatsapp_webhook(payload)


@router.get("/capabilities")
async def get_whatsapp_capabilities(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return WhatsAppService(db).get_capabilities()


@router.get("/templates")
async def list_whatsapp_templates(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return {"items": await WhatsAppService(db).list_templates()}


@router.post("/send/text")
async def send_text(
    dto: SendWhatsAppTextSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await WhatsAppService(db).send_text_message(
        conversation_id=dto.conversationId,
        text_body=dto.text,
        sent_by="HUMAN",
        reply_to_wa_message_id=dto.replyToWaMessageId,
    )


@router.post("/send/media")
async def send_media(
    conversationId: str = Form(...),
    mediaType: str = Form(...),
    caption: str = Form(default=""),
    replyToWaMessageId: str = Form(default=""),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    file_bytes = await file.read()
    if len(file_bytes) > 16 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Media file must be under 16MB")
    return await WhatsAppService(db).send_media_message(
        conversation_id=conversationId,
        media_type=mediaType,
        file_bytes=file_bytes,
        filename=file.filename or "attachment.bin",
        mime_type=file.content_type or "application/octet-stream",
        caption=caption or None,
        sent_by="HUMAN",
        reply_to_wa_message_id=replyToWaMessageId or None,
    )


@router.post("/start-chat")
async def start_whatsapp_chat(
    dto: StartWhatsAppChatSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await WhatsAppService(db).start_whatsapp_chat(
        lead_id=dto.leadId,
        phone_number=dto.phoneNumber,
        business_name=dto.businessName,
    )


@router.post("/send/template")
async def send_template(
    dto: SendWhatsAppTemplateSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await WhatsAppService(db).send_template_message(
        lead_id=dto.leadId,
        template_name=dto.templateName,
        language_code=dto.languageCode,
        components=dto.components,
        conversation_id=dto.conversationId,
    )


@router.post("/send/interactive")
async def send_interactive(
    dto: SendInteractiveSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await WhatsAppService(db).send_interactive_buttons(
        conversation_id=dto.conversationId,
        body_text=dto.bodyText,
        buttons=dto.buttons,
    )


@router.post("/send/reaction")
async def send_reaction(
    dto: SendReactionSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await WhatsAppService(db).send_reaction(
        conversation_id=dto.conversationId,
        target_wa_message_id=dto.targetWaMessageId,
        emoji=dto.emoji,
    )


@router.post("/consent")
async def update_consent(
    dto: UpdateConsentSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await WhatsAppService(db).update_consent(
        lead_id=dto.leadId,
        consent_status=dto.consentStatus,
        opt_in_source=dto.optInSource,
        opt_in_note=dto.optInNote,
    )


@router.get("/media/{media_key:path}")
async def serve_whatsapp_media(
    media_key: str,
    request: Request,
    storage: StorageService = Depends(get_storage),
    current_user: User = Depends(get_current_user),
):
    data = await asyncio.to_thread(storage.download_file, media_key)
    if not data:
        raise HTTPException(status_code=404, detail="Media not found")
    ext = media_key.split(".")[-1].lower()
    mime_map = {
        "ogg": "audio/ogg",
        "oga": "audio/ogg",
        "opus": "audio/opus",
        "webm": "audio/webm",
        "m4a": "audio/mp4",
        "aac": "audio/aac",
        "mp3": "audio/mpeg",
        "wav": "audio/wav",
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "webp": "image/webp",
        "mp4": "video/mp4",
        "pdf": "application/pdf",
    }
    media_type = mime_map.get(ext, "application/octet-stream")
    total_len = len(data)
    range_header = request.headers.get("range")
    base_headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "public, max-age=86400",
    }
    if range_header and range_header.startswith("bytes="):
        try:
            range_spec = range_header.replace("bytes=", "").split(",")[0].strip()
            start_str, end_str = range_spec.split("-")
            start = int(start_str) if start_str else 0
            end = int(end_str) if end_str else total_len - 1
            start = max(0, min(start, total_len - 1))
            end = max(start, min(end, total_len - 1))
            chunk = data[start : end + 1]
            return Response(
                content=chunk,
                status_code=206,
                media_type=media_type,
                headers={
                    **base_headers,
                    "Content-Range": f"bytes {start}-{end}/{total_len}",
                    "Content-Length": str(len(chunk)),
                },
            )
        except Exception:
            pass
    return Response(content=data, media_type=media_type, headers={**base_headers, "Content-Length": str(total_len)})
