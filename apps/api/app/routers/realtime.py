"""Real-time SSE event stream router for Inbox messages & incoming call alerts."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from ..dependencies import get_current_user
from ..models.user import User
from ..services.realtime_hub import subscribe_realtime_events

router = APIRouter(prefix="/api/realtime", tags=["Realtime"])


@router.get("/stream")
async def stream_events(request: Request, current_user: User = Depends(get_current_user)):
    return StreamingResponse(
        subscribe_realtime_events(request=request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
