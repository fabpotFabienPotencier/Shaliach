"""FixHubTech AI Sales Agent, Knowledge Base & Follow-Up Manager Router."""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..dependencies import get_current_user
from ..models.user import User
from ..services.ai_sales_agent import AISalesAgentService
from ..services.follow_up_service import FollowUpService

router = APIRouter(prefix="/api/sales-agent", tags=["AI Sales Agent"])


class KnowledgeEntrySchema(BaseModel):
    category: str = Field(default="SERVICE", min_length=2)
    title: str = Field(min_length=2)
    content: str = Field(min_length=5)
    currency: str = "USD"
    standardPrice: float | None = None
    minPrice: float | None = None
    maxDiscountPct: float = Field(default=10, ge=0, le=50)
    deliveryTimeline: str | None = None
    requiresManualApproval: bool = False
    isActive: bool = True


class TestSalesAgentSchema(BaseModel):
    message: str = Field(min_length=1)
    channel: str = "WHATSAPP"
    businessName: str = "Sample Business"
    category: str = "Restaurants and premium dining"
    isConfirmationStep: bool = False


class ScheduleFollowUpSchema(BaseModel):
    leadId: str = Field(min_length=1)
    conversationId: str | None = None
    channel: str = "EMAIL"
    delayDays: int | None = Field(default=None, ge=1, le=30)
    subjectHint: str | None = None
    messagePreview: str | None = None


@router.get("/knowledge")
async def list_knowledge(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return {"items": await AISalesAgentService(db).list_knowledge(active_only=False)}


@router.post("/knowledge")
async def create_knowledge(
    dto: KnowledgeEntrySchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await AISalesAgentService(db).upsert_knowledge(dto.model_dump())


@router.put("/knowledge/{entry_id}")
async def update_knowledge(
    entry_id: str,
    dto: KnowledgeEntrySchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await AISalesAgentService(db).upsert_knowledge(dto.model_dump(), entry_id=entry_id)


@router.delete("/knowledge/{entry_id}")
async def delete_knowledge(
    entry_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ok = await AISalesAgentService(db).delete_knowledge(entry_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Knowledge entry not found")
    return {"success": True}


@router.post("/test-reply")
async def test_sales_agent_reply(
    dto: TestSalesAgentSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await AISalesAgentService(db).generate_grounded_reply(
        prospect_message=dto.message,
        lead={"businessName": dto.businessName, "category": dto.category},
        channel=dto.channel,
        is_confirmation_step=dto.isConfirmationStep,
    )


@router.get("/follow-ups")
async def list_follow_ups(
    status: str = Query(default="ALL"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = FollowUpService(db)
    return {
        "rules": await svc.get_rules(),
        "items": await svc.list_tasks(status=status),
    }


@router.post("/follow-ups")
async def create_follow_up(
    dto: ScheduleFollowUpSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    task = await FollowUpService(db).schedule_follow_up(
        lead_id=dto.leadId,
        conversation_id=dto.conversationId,
        channel=dto.channel,
        delay_days=dto.delayDays,
        subject_hint=dto.subjectHint,
        message_preview=dto.messagePreview,
    )
    return {"success": bool(task), "taskId": task.id if task else None}


@router.post("/follow-ups/cancel/{lead_id}")
async def cancel_follow_ups(
    lead_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    cancelled = await FollowUpService(db).cancel_pending_for_lead(
        lead_id=lead_id,
        outcome="Cancelled manually from Follow-Up Manager",
    )
    return {"success": True, "cancelledCount": cancelled}
