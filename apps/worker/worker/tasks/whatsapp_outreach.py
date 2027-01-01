"""
Shaliach AI — Anti-Ban Paced WhatsApp Template Outreach Worker.
Safely sends approved Meta opener templates with:
  - Conservative daily warm-up cap (default 12/day for TIER_250)
  - Batch cool-down / resting windows (default 4 messages, then 90-min rest)
  - Business-hours-only sending & weekend rest
  - Live Meta phone quality_rating circuit breaker (auto-pauses if != GREEN)
  - Consecutive error circuit breaker (auto-pauses after 3 errors)
  - Dynamic template verification & language resolution (no en vs en_US bugs)
  - Strict ChannelConsent (GRANTED) & zero double-hitting across Email/WhatsApp
"""

from datetime import datetime, timezone
import logging
import re
from typing import Any
import httpx
from sqlalchemy import select, and_, or_

from app.config import get_settings
from app.database import async_session_factory
from app.enums import ChannelType, CrmStatus, ValidationStatus
from app.models.channel_consent import ChannelConsent
from app.models.conversation import WhatsAppMessage
from app.models.email import EmailMessage
from app.models.lead import Lead
from app.models.setting import Setting
from app.models.suppression import SuppressionEntry
from app.redis_client import get_redis
from app.services.telegram_service import get_telegram_service
from app.services.whatsapp_service import WhatsAppService

logger = logging.getLogger("shaliach.worker.wa_outreach")


def is_within_wa_sending_window(
    now_utc: datetime | None = None,
    start_hour_utc: int = 8,
    end_hour_utc: int = 17,
    allow_weekends: bool = False,
) -> bool:
    """Restrict business-initiated WhatsApp openers to business hours (default 9 AM - 6 PM WAT / Mon-Fri)."""
    ref = now_utc or datetime.now(timezone.utc)
    if not allow_weekends and ref.weekday() >= 5:
        return False
    return start_hour_utc <= ref.hour < end_hour_utc


def evaluate_wa_safety_gate(
    daily_sent: int,
    daily_limit: int,
    batch_sent: int,
    batch_size: int,
    cooldown_active: bool,
    quality_rating: str | None,
    consecutive_errors: int,
) -> tuple[bool, str]:
    """
    Evaluate all anti-ban circuit breakers before initiating a WhatsApp template send.
    Returns (allowed, reason).
    """
    q = (quality_rating or "UNKNOWN").strip().upper()
    if q not in ("GREEN", "UNKNOWN"):
        return False, f"quality_not_green:{q}"
    if consecutive_errors >= 3:
        return False, f"error_circuit_breaker:{consecutive_errors}"
    if daily_sent >= max(1, daily_limit):
        return False, f"daily_limit_reached:{daily_sent}/{daily_limit}"
    if cooldown_active:
        return False, "resting_cooldown_active"
    if batch_sent >= max(1, batch_size):
        return False, f"batch_rest_needed:{batch_sent}/{batch_size}"
    return True, "ok"


def build_template_components(template_obj: dict[str, Any], business_name: str) -> tuple[list[dict[str, Any]], str]:
    """
    Inspect an approved Meta template's BODY component and build the exact matching
    API `components` payload plus a human-readable preview text for the Inbox & AI memory.
    Handles numbered (`{{1}}`), named (`{{business_name}}`), or variable-free templates.
    """
    clean_biz = (business_name or "your business").strip()
    body_text = ""
    for comp in template_obj.get("components") or []:
        if (comp.get("type") or "").upper() == "BODY":
            body_text = comp.get("text") or ""
            break

    if not body_text:
        return [], f"Hi, just curious — are you the owner of {clean_biz}?"

    # Named variables (e.g. {{business_name}})
    named_vars = re.findall(r"\{\{([a-zA-Z_][a-zA-Z0-9_]*)\}\}", body_text)
    if named_vars:
        params = [{"type": "text", "parameter_name": v, "text": clean_biz} for v in named_vars]
        preview = re.sub(r"\{\{[a-zA-Z_][a-zA-Z0-9_]*\}\}", clean_biz, body_text)
        return [{"type": "body", "parameters": params}], preview

    # Numbered variables (e.g. {{1}})
    num_vars = re.findall(r"\{\{(\d+)\}\}", body_text)
    if num_vars:
        params = [{"type": "text", "text": clean_biz} for _ in num_vars]
        preview = re.sub(r"\{\{\d+\}\}", clean_biz, body_text)
        return [{"type": "body", "parameters": params}], preview

    return [], body_text


async def _load_wa_outreach_config(db) -> dict[str, Any]:
    keys = [
        "wa_outreach_enabled",
        "wa_require_explicit_consent",
        "wa_opener_template_name",
        "wa_daily_limit",
        "wa_batch_size",
        "wa_rest_minutes",
    ]
    rows = (await db.execute(select(Setting).where(Setting.key.in_(keys)))).scalars().all()
    cfg = {r.key: r.value for r in rows}

    def _int(val: Any, default: int, lo: int, hi: int) -> int:
        try:
            return max(lo, min(hi, int(val)))
        except Exception:
            return default

    return {
        "enabled": str(cfg.get("wa_outreach_enabled") or "false").lower() == "true",
        "require_consent": str(cfg.get("wa_require_explicit_consent") or "true").lower() != "false",
        "template_name": str(cfg.get("wa_opener_template_name") or "fixhubtech_intro_v1").strip(),
        "daily_limit": _int(cfg.get("wa_daily_limit"), 12, 1, 200),
        "batch_size": _int(cfg.get("wa_batch_size"), 4, 1, 20),
        "rest_minutes": _int(cfg.get("wa_rest_minutes"), 90, 15, 360),
    }


async def auto_drip_whatsapp_outreach(ctx: dict) -> dict[str, Any]:
    """Scheduled task: sends at most 1 approved Meta opener template per tick with full anti-ban protection."""
    settings = get_settings()
    if not settings.WHATSAPP_PHONE_NUMBER_ID or not settings.WHATSAPP_ACCESS_TOKEN:
        return {"status": "whatsapp_not_configured"}

    redis = get_redis()
    if await redis.get("autopilot:whatsapp:paused"):
        return {"status": "paused"}

    if not is_within_wa_sending_window():
        return {"status": "outside_business_hours"}

    today_key = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    async with async_session_factory() as db:
        cfg = await _load_wa_outreach_config(db)
        if not cfg["enabled"]:
            return {"status": "disabled"}

        daily_sent = int(await redis.get(f"wa_outreach:daily_sent:{today_key}") or 0)
        batch_sent = int(await redis.get("wa_outreach:batch_sent") or 0)
        cooldown_active = bool(await redis.get("wa_outreach:cooldown"))
        consecutive_errors = int(await redis.get("wa_outreach:consecutive_errors") or 0)

        wa_svc = WhatsAppService(db)
        quality_rating = await wa_svc.get_phone_quality_rating()

        allowed, reason = evaluate_wa_safety_gate(
            daily_sent=daily_sent,
            daily_limit=cfg["daily_limit"],
            batch_sent=batch_sent,
            batch_size=cfg["batch_size"],
            cooldown_active=cooldown_active,
            quality_rating=quality_rating,
            consecutive_errors=consecutive_errors,
        )

        if not allowed:
            if reason.startswith("quality_not_green") or reason.startswith("error_circuit_breaker"):
                await redis.set("autopilot:whatsapp:paused", "1", ex=86400)
                await get_telegram_service().notify_integration_failure(
                    "WhatsApp Anti-Ban Auto-Pause",
                    f"Paused outbound WhatsApp outreach for 24h ({reason}). Check Meta WhatsApp Manager quality rating.",
                )
            elif reason.startswith("batch_rest_needed"):
                rest_sec = cfg["rest_minutes"] * 60
                await redis.set("wa_outreach:cooldown", "1", ex=rest_sec)
                await redis.set("wa_outreach:batch_sent", "0", ex=rest_sec + 3600)
                logger.info(f"WhatsApp batch complete — resting for {cfg['rest_minutes']} minutes.")
            return {"status": "blocked", "reason": reason}

        # Verify exact approved template & language code directly from Meta Graph API
        templates = await wa_svc.list_templates()
        approved_tpl = next(
            (
                t for t in templates
                if t.get("name") == cfg["template_name"] and (t.get("status") or "").upper() == "APPROVED"
            ),
            None,
        )
        if not approved_tpl:
            return {"status": "template_not_approved", "templateName": cfg["template_name"]}

        # Select 1 highest-scoring, uncontacted, non-suppressed lead with a WhatsApp/phone number.
        # Respects wa_require_explicit_consent (default ON). Never messages REVOKED contacts.
        revoked_ids = select(ChannelConsent.lead_id).where(
            and_(
                ChannelConsent.channel == ChannelType.WHATSAPP.value,
                ChannelConsent.consent_status == "REVOKED",
            )
        )
        base_filters = [
            or_(Lead.whatsapp_number.is_not(None), Lead.phone.is_not(None)),
            Lead.validation_status != ValidationStatus.SUPPRESSED.value,
            Lead.crm_status.in_([
                CrmStatus.IMPORTED.value,
                CrmStatus.RESEARCHED.value,
                CrmStatus.QUALIFIED.value,
                CrmStatus.OUTREACH_ELIGIBLE.value,
            ]),
            or_(Lead.priority.is_(None), Lead.priority != "NOT_ELIGIBLE"),
            Lead.last_contacted_at.is_(None),
            ~Lead.id.in_(revoked_ids),
            ~Lead.id.in_(select(EmailMessage.lead_id)),
            ~Lead.id.in_(select(WhatsAppMessage.lead_id)),
        ]

        if cfg["require_consent"]:
            stmt = (
                select(Lead)
                .join(
                    ChannelConsent,
                    and_(
                        ChannelConsent.lead_id == Lead.id,
                        ChannelConsent.channel == ChannelType.WHATSAPP.value,
                        ChannelConsent.consent_status == "GRANTED",
                    ),
                )
                .where(and_(*base_filters))
                .order_by(Lead.lead_score.desc().nullslast(), Lead.created_at.asc())
                .limit(1)
            )
        else:
            stmt = (
                select(Lead)
                .where(and_(*base_filters))
                .order_by(Lead.lead_score.desc().nullslast(), Lead.created_at.asc())
                .limit(1)
            )
        lead = (await db.execute(stmt)).scalar_one_or_none()
        if not lead:
            return {"status": "no_eligible_consented_leads" if cfg["require_consent"] else "no_eligible_leads"}

        # Double-check email suppression if email exists
        if lead.normalized_email:
            supp = (
                await db.execute(
                    select(SuppressionEntry.id).where(SuppressionEntry.normalized_email == lead.normalized_email).limit(1)
                )
            ).scalar_one_or_none()
            if supp:
                lead.validation_status = ValidationStatus.SUPPRESSED.value
                lead.crm_status = CrmStatus.SUPPRESSED.value
                await db.commit()
                return {"status": "skipped_suppressed_lead"}

        components, preview_text = build_template_components(approved_tpl, lead.business_name or "your business")
        language_code = approved_tpl.get("language") or "en"

        try:
            res = await wa_svc.send_template_message(
                lead_id=lead.id,
                template_name=approved_tpl["name"],
                language_code=language_code,
                components=components or None,
                preview_text=preview_text,
                require_consent=cfg["require_consent"],
            )
            lead.crm_status = CrmStatus.CONTACTED.value
            lead.last_contacted_at = datetime.now(timezone.utc)
            await db.commit()

            new_daily = await redis.incr(f"wa_outreach:daily_sent:{today_key}")
            await redis.expire(f"wa_outreach:daily_sent:{today_key}", 86400 * 2)
            new_batch = await redis.incr("wa_outreach:batch_sent")
            await redis.expire("wa_outreach:batch_sent", 86400)
            await redis.set("wa_outreach:consecutive_errors", "0", ex=86400)

            # Start resting window immediately upon finishing a batch
            if new_batch >= cfg["batch_size"]:
                rest_sec = cfg["rest_minutes"] * 60
                await redis.set("wa_outreach:cooldown", "1", ex=rest_sec)
                await redis.set("wa_outreach:batch_sent", "0", ex=rest_sec + 3600)

            logger.info(
                f"WhatsApp template '{approved_tpl['name']}' ({language_code}) sent to {lead.business_name} "
                f"[daily {new_daily}/{cfg['daily_limit']}, batch {new_batch}/{cfg['batch_size']}]"
            )
            return {
                "status": "sent",
                "leadId": lead.id,
                "business": lead.business_name,
                "template": approved_tpl["name"],
                "language": language_code,
                "dailySent": new_daily,
                "waMessageId": res.get("waMessageId"),
            }
        except Exception as e:
            errs = await redis.incr("wa_outreach:consecutive_errors")
            await redis.expire("wa_outreach:consecutive_errors", 86400)
            logger.error(f"WhatsApp outreach error ({errs}/3) for lead {lead.id}: {e}")
            if errs >= 3:
                await redis.set("autopilot:whatsapp:paused", "1", ex=86400)
                await get_telegram_service().notify_integration_failure(
                    "WhatsApp Anti-Ban Auto-Pause",
                    f"Paused outbound WhatsApp outreach after 3 consecutive errors. Latest: {e}",
                )
            return {"status": "error", "error": str(e), "consecutiveErrors": errs}
