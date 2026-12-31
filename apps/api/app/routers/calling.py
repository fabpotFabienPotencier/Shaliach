"""WhatsApp Business Calling API, Browser Answering, Voice AI & LiveKit Router."""

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..dependencies import get_current_user
from ..models.user import User
from ..services.calling_service import CallingService

router = APIRouter(prefix="/api/calls", tags=["Calling"])


class CallActionSchema(BaseModel):
    action: str = Field(pattern="^(pre_accept|accept|reject|terminate)$")
    sdpAnswer: str | None = None
    handlerType: str = "HUMAN"


class OutboundCallSchema(BaseModel):
    leadId: str = Field(min_length=1)
    sdpOffer: str = Field(min_length=10)


class TransferCallSchema(BaseModel):
    targetHandler: str = Field(pattern="^(AI|HUMAN|TRANSFERRED)$")
    notes: str | None = None


class CallNotesSchema(BaseModel):
    operatorNotes: str | None = None
    transcript: str | None = None


@router.get("/eligibility")
async def get_calling_eligibility(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return CallingService(db).get_eligibility()


@router.get("")
async def list_calls(
    status: str = Query(default="ALL"),
    limit: int = Query(default=50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return {"items": await CallingService(db).list_calls(status=status, limit=limit)}


@router.post("/{call_id}/action")
async def call_action(
    call_id: str,
    dto: CallActionSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await CallingService(db).respond_to_call(
        call_id=call_id,
        action=dto.action,
        sdp_answer=dto.sdpAnswer,
        handler_type=dto.handlerType,
    )


@router.post("/outbound")
async def initiate_outbound_call(
    dto: OutboundCallSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await CallingService(db).initiate_outbound_call(dto.leadId, dto.sdpOffer)


@router.post("/permission/{lead_id}")
async def request_call_permission(
    lead_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await CallingService(db).request_call_permission(lead_id)


@router.post("/{call_id}/transfer")
async def transfer_call(
    call_id: str,
    dto: TransferCallSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await CallingService(db).transfer_call(call_id, dto.targetHandler, dto.notes)


@router.put("/{call_id}/notes")
async def save_call_notes(
    call_id: str,
    dto: CallNotesSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await CallingService(db).save_call_notes(call_id, dto.operatorNotes, dto.transcript)


@router.post("/{call_id}/voice-turn")
async def process_voice_turn(
    call_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    audio_bytes = await file.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Audio payload is empty")
    return await CallingService(db).process_voice_audio_turn(
        call_id=call_id,
        audio_bytes=audio_bytes,
        filename=file.filename or "turn.ogg",
    )


@router.get("/{call_id}/livekit-token")
async def get_livekit_token(
    call_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return CallingService(db).get_livekit_join_token(call_id, identity=current_user.email or "operator")
