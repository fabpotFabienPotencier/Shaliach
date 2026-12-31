"""Inbox router."""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..dependencies import get_current_user
from ..models.user import User
from ..schemas.inbox import SendReplySchema, ComposeMessageSchema
from ..services.audit_service import AuditService
from ..services.inbox_service import InboxService

router = APIRouter(prefix="/api/inbox", tags=["Inbox"])


class AssignmentSchema(BaseModel):
    assignedTo: str = Field(pattern="^(AI|HUMAN)$")
    aiEnabled: bool
    reason: str | None = None


def get_inbox_service(db: AsyncSession = Depends(get_db)) -> InboxService:
    audit = AuditService(db)
    return InboxService(db, audit)


@router.get("")
async def list_conversations(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    view: str = Query(default="ALL"),
    channel: str = Query(default="ALL"),
    service: InboxService = Depends(get_inbox_service),
    current_user: User = Depends(get_current_user),
):
    return await service.list_conversations(limit, offset, view=view, channel=channel)


@router.put("/{conversation_id}/assignment")
async def set_assignment(
    conversation_id: str,
    dto: AssignmentSchema,
    service: InboxService = Depends(get_inbox_service),
    current_user: User = Depends(get_current_user),
):
    return await service.set_assignment(
        conversation_id,
        assigned_to=dto.assignedTo,
        ai_enabled=dto.aiEnabled,
        reason=dto.reason,
        user_id=current_user.id,
    )


@router.post("/compose")
async def compose_message(
    dto: ComposeMessageSchema,
    service: InboxService = Depends(get_inbox_service),
    current_user: User = Depends(get_current_user),
):
    return await service.compose_message(dto, current_user.id)


@router.get("/{conversation_id}")
async def get_conversation(
    conversation_id: str,
    service: InboxService = Depends(get_inbox_service),
    current_user: User = Depends(get_current_user),
):
    return await service.get_conversation_by_id(conversation_id)


@router.post("/{conversation_id}/reply")
async def send_reply(
    conversation_id: str,
    dto: SendReplySchema,
    service: InboxService = Depends(get_inbox_service),
    current_user: User = Depends(get_current_user),
):
    return await service.send_reply(conversation_id, dto, current_user.id)


@router.delete("/{conversation_id}")
async def delete_conversation(
    conversation_id: str,
    service: InboxService = Depends(get_inbox_service),
    current_user: User = Depends(get_current_user),
):
    """Deletes a conversation and its messages."""
    return await service.delete_conversation(conversation_id, current_user.id)
