"""
Shaliach AI — Autopilot Engine & Telegram Interactive Bot Controller.
Handles:
1. Scheduled continuous lead discovery across rotating high-converting niches.
2. Safe human-paced drip outreach (max 40 emails/day to ensure 100% deliverability).
3. Live Telegram command listener (/stats, /find, /pause, /resume).
"""

import asyncio
from datetime import datetime, timezone, timedelta
import html
import json

import logging
import re
import secrets
import httpx
from sqlalchemy import select, func, and_, or_

from app.config import get_settings
from app.database import async_session_factory
from app.redis_client import get_redis
from app.models.lead import Lead
from app.models.campaign import Campaign
from app.models.email import EmailMessage
from app.models.conversation import InboundMessage
from app.models.setting import Setting
from app.models.suppression import SuppressionEntry
from app.enums import ValidationStatus, CrmStatus, EmailStatus
from app.services.lead_finder import LeadFinderService
from app.services.lead_research import (
    DEFAULT_TARGET_MARKETS,
    DEFAULT_TARGET_CATEGORIES,
    DEFAULT_OPENING_TEMPLATE,
    DEFAULT_FOLLOWUP_TEMPLATE,
)
from app.services.telegram_service import get_telegram_service
from ..ai_provider import GroqAiProvider

logger = logging.getLogger("shaliach.worker.autopilot")

TARGET_NICHES = DEFAULT_TARGET_CATEGORIES
TARGET_CITIES = [m["label"] for m in DEFAULT_TARGET_MARKETS if m.get("enabled", True)]


async def _load_runtime_targeting_config(db) -> dict:
    """Load configurable target markets, categories, daily target, and outreach hooks from Postgres settings."""
    rows = (await db.execute(select(Setting))).scalars().all()
    cfg = {r.key: r.value for r in rows}

    markets = DEFAULT_TARGET_MARKETS
    if cfg.get("discovery_target_markets"):
        try:
            parsed_m = json.loads(cfg["discovery_target_markets"])
            if isinstance(parsed_m, list) and parsed_m:
                markets = parsed_m
        except Exception:
            pass

    enabled_locations = [m.get("label") for m in markets if m.get("enabled", True) and m.get("label")]
    if not enabled_locations:
        enabled_locations = TARGET_CITIES

    categories = DEFAULT_TARGET_CATEGORIES
    if cfg.get("discovery_target_categories"):
        try:
            parsed_c = json.loads(cfg["discovery_target_categories"])
            if isinstance(parsed_c, list) and parsed_c:
                categories = [str(x).strip() for x in parsed_c if str(x).strip()]
        except Exception:
            pass

    try:
        daily_target = max(10, min(100, int(cfg.get("discovery_daily_target") or 40)))
    except Exception:
        daily_target = 40

    return {
        "locations": enabled_locations,
        "categories": categories,
        "daily_target": daily_target,
        "opening_template": str(cfg.get("outreach_opening_template") or DEFAULT_OPENING_TEMPLATE),
        "followup_template": str(cfg.get("outreach_followup_template") or DEFAULT_FOLLOWUP_TEMPLATE),
    }


async def auto_discover_leads(ctx: dict) -> dict:
    """Scheduled task: Discovers & researches fresh prospects across configurable markets and categories."""
    redis = get_redis()
    is_paused = await redis.get("autopilot:discovery:paused")
    if is_paused:
        logger.info("Autopilot lead discovery is paused.")
        return {"status": "paused"}

    today_key = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    async with async_session_factory() as db:
        runtime_cfg = await _load_runtime_targeting_config(db)
        daily_target = runtime_cfg["daily_target"]
        researched_today = int(await redis.get(f"discovery:daily_researched:{today_key}") or 0)
        if researched_today >= daily_target:
            logger.info(f"Daily researched prospect target reached ({researched_today}/{daily_target}).")
            return {"status": "daily_target_reached", "researchedToday": researched_today}

        active_categories = runtime_cfg["categories"]
        active_locations = runtime_cfg["locations"]

        idx = int(await redis.get("autopilot:rotation_idx") or 0)
        niche = active_categories[idx % len(active_categories)]
        city = active_locations[(idx // len(active_categories)) % len(active_locations)]
        await redis.set("autopilot:rotation_idx", str(idx + 1))

        # Deep pagination cursor per (niche, city) so repeated visits dig deeper (pages 1..8) instead of looping Page 1
        safe_niche = re.sub(r"[^a-z0-9]+", "_", niche.lower()).strip("_")
        safe_city = re.sub(r"[^a-z0-9]+", "_", city.lower()).strip("_")
        page_key = f"autopilot:b2b_page:{safe_niche}:{safe_city}"
        current_page = int(await redis.get(page_key) or 1)
        if current_page > 8:
            current_page = 1
        await redis.set(page_key, str(current_page + 1))

        remaining_quota = max(1, min(15, daily_target - researched_today))
        logger.info(f"Autopilot discovering leads for category='{niche}', market='{city}', page={current_page}, limit={remaining_quota}")

        finder = LeadFinderService(db=db)
        result = await finder.discover_leads(
            niche=niche,
            location=city,
            limit=remaining_quota,
            save_to_db=True,
            page=current_page,
        )

        leads = result.get("leads", [])
        saved_count = result.get("savedToDatabase", 0)
        if saved_count > 0:
            await redis.incrby(f"discovery:daily_researched:{today_key}", saved_count)
            await redis.expire(f"discovery:daily_researched:{today_key}", 86400 * 2)

        if leads:
            sample_leads = [
                {
                    "business_name": l.get("business_name"),
                    "first_name": l.get("first_name"),
                    "email": l.get("email"),
                    "phone": l.get("phone") or l.get("whatsapp_number"),
                    "score": l.get("lead_score"),
                    "priority": l.get("priority"),
                }
                for l in leads[:4]
            ]
            tg = get_telegram_service()
            await tg.notify_leads_discovered(
                niche=niche,
                location=city,
                count=len(leads),
                sample_leads=sample_leads,
            )

    return {
        "status": "completed",
        "niche": niche,
        "city": city,
        "page": current_page,
        "found": len(leads),
        "saved": saved_count,
    }


async def auto_drip_outreach(ctx: dict) -> dict:
    """Scheduled task: Safely sends 1 personalized outreach email at a time to prevent spam penalties."""
    redis = get_redis()
    is_paused = await redis.get("autopilot:drip:paused")
    if is_paused:
        logger.info("Autopilot drip outreach is paused.")
        return {"status": "paused"}

    # Check daily send limit (max 40 emails/day keeps sender domain 100% healthy and in free tier)
    today_key = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    daily_count = int(await redis.get(f"outreach:daily_sent:{today_key}") or 0)
    if daily_count >= 40:
        logger.info(f"Daily safe threshold reached ({daily_count}/40). Resting until tomorrow.")
        return {"status": "daily_limit_reached", "sentToday": daily_count}

    # Only send during standard business hours (13:00 to 22:00 UTC = 9 AM to 6 PM US)
    now_utc = datetime.now(timezone.utc)
    if not (12 <= now_utc.hour <= 22):
        logger.info(f"Outside US business hours (current UTC hour: {now_utc.hour}). Pausing drip.")
        return {"status": "outside_hours"}

    async with async_session_factory() as db:
        runtime_cfg = await _load_runtime_targeting_config(db)

        # 1. PRIORITY: Check if any contacted lead is due for a 3-day evidence-based follow-up bump
        three_days_ago = datetime.now(timezone.utc) - timedelta(days=3)
        fourteen_days_ago = datetime.now(timezone.utc) - timedelta(days=14)

        follow_up_stmt = (
            select(Lead)
            .outerjoin(
                EmailMessage,
                and_(EmailMessage.lead_id == Lead.id, EmailMessage.is_follow_up == True),
            )
            .where(
                and_(
                    Lead.email.is_not(None),
                    Lead.normalized_email.is_not(None),
                    ~Lead.normalized_email.in_(select(SuppressionEntry.normalized_email)),
                    Lead.crm_status == CrmStatus.CONTACTED.value,
                    Lead.last_contacted_at <= three_days_ago,
                    Lead.last_contacted_at >= fourteen_days_ago,
                    Lead.last_reply_at.is_(None),
                    EmailMessage.id.is_(None),
                    or_(Lead.source.is_(None), ~Lead.source.like("social_collab_%")),
                )
            )
            .order_by(Lead.last_contacted_at.asc())
            .limit(1)
        )
        followup_lead = (await db.execute(follow_up_stmt)).scalar_one_or_none()

        if followup_lead:
            biz_name = followup_lead.business_name or "there"
            first_name = followup_lead.first_name or ""
            niche = followup_lead.category or "business"
            research = followup_lead.research_summary or {}
            opps = research.get("opportunitiesDetected") or []
            opportunity_hint = opps[0].lower() if opps else "a digital conversion opportunity that could bring more direct customers"

            # Find previous email subject to keep the natural thread
            prev_msg_stmt = (
                select(EmailMessage)
                .where(and_(EmailMessage.lead_id == followup_lead.id, EmailMessage.is_follow_up == False))
                .order_by(EmailMessage.created_at.desc())
                .limit(1)
            )
            prev_msg = (await db.execute(prev_msg_stmt)).scalar_one_or_none()
            orig_subject = prev_msg.subject if prev_msg else f"Quick question about {biz_name}"
            follow_subject = orig_subject if orig_subject.lower().startswith("re:") else f"Re: {orig_subject}"

            ai = GroqAiProvider()
            followup_hook = runtime_cfg["followup_template"].format(
                business_name=biz_name,
                opportunity_hint=opportunity_hint,
            )
            bump_prompt = (
                f"Write a friendly 2-sentence follow-up email to {first_name or biz_name} ({niche}). "
                f"Sender is Joshua Caleb (FixHubTech). Keep it under 50 words, conversational, no tech jargon. "
                f"Include this evidence-based angle: '{followup_hook}'. "
                f"Do NOT invent any other claims outside: {opportunity_hint}."
            )
            default_bump = (
                f"Hi {first_name or 'there'},\n\n"
                f"{followup_hook}\n\n"
                f"Best,\nJoshua Caleb\nFixHubTech"
            )

            try:
                gen_res = await ai.generate_outreach(
                    prospect_name=first_name or biz_name,
                    company_name=biz_name,
                    industry=niche,
                    prompt_guidelines=bump_prompt,
                )
                bump_text = gen_res.get("textBody") or default_bump
            except Exception as e:
                logger.warning(f"Follow-up AI generation fallback: {e}")
                bump_text = default_bump

            bump_html = f"<p>{bump_text.replace(chr(10), '<br/>')}</p>"

            idempotency_key = secrets.token_hex(16)
            email_msg = EmailMessage(
                lead_id=followup_lead.id,
                from_email="outreach@fixhubtech.com",
                from_name="Joshua Caleb",
                reply_to_email="outreach@fixhubtech.com",
                to_email=followup_lead.email,
                subject=follow_subject,
                text_body=bump_text,
                html_body=bump_html,
                status=EmailStatus.APPROVED.value,
                is_follow_up=True,
                idempotency_key=idempotency_key,
            )
            db.add(email_msg)
            followup_lead.last_contacted_at = datetime.now(timezone.utc)
            await db.commit()

            from app.queue import get_queue
            queue = await get_queue()
            await queue.enqueue_job("send_email", email_message_id=email_msg.id)

            await redis.incr(f"outreach:daily_sent:{today_key}")
            await redis.expire(f"outreach:daily_sent:{today_key}", 86400 * 2)

            logger.info(f"Autopilot sent 3-day follow-up bump to {followup_lead.email} ({biz_name})")
            return {"status": "follow_up_sent", "email": followup_lead.email, "business": biz_name}

        # 2. Proceed with highest-scoring uncontacted, non-suppressed lead with verified email
        stmt = (
            select(Lead)
            .where(
                and_(
                    Lead.email.is_not(None),
                    Lead.normalized_email.is_not(None),
                    ~Lead.normalized_email.in_(select(SuppressionEntry.normalized_email)),
                    ~Lead.id.in_(select(EmailMessage.lead_id)),
                    Lead.validation_status.in_([ValidationStatus.VALID.value, ValidationStatus.RISKY.value]),
                    Lead.crm_status.in_([
                        CrmStatus.IMPORTED.value,
                        CrmStatus.RESEARCHED.value,
                        CrmStatus.QUALIFIED.value,
                        CrmStatus.OUTREACH_ELIGIBLE.value,
                        CrmStatus.VALIDATED.value,
                    ]),
                    or_(Lead.priority.is_(None), Lead.priority != "NOT_ELIGIBLE"),
                    Lead.last_contacted_at.is_(None),
                    or_(
                        Lead.source.is_(None),
                        and_(~Lead.source.like("social_collab_%"), ~Lead.source.like("social_biz_%")),
                    ),
                )
            )
            .order_by(Lead.lead_score.desc().nullslast(), Lead.created_at.desc())
            .limit(1)
        )
        lead = (await db.execute(stmt)).scalar_one_or_none()
        if not lead:
            return {"status": "no_pending_leads"}

        # Generate curiosity-first outreach email via Groq AI
        ai = GroqAiProvider()
        biz_name = lead.business_name or "there"
        first_name = lead.first_name or ""
        niche = lead.category or "business"
        city_loc = ", ".join([p for p in [lead.city, lead.country] if p])
        opening_line = runtime_cfg["opening_template"].format(business_name=biz_name)

        is_social = bool(lead.source and lead.source.startswith("social_collab_"))

        if is_social:
            platform_name = (lead.source or "").replace("social_collab_", "").title()
            prompt = (
                f"Write a short, friendly, direct 1-to-1 collaboration inquiry email to {biz_name} (a brand/creator on {platform_name}). "
                f"Sender is Joshua Caleb (FixHubTech / Shaliach AI). "
                f"Tone: Casual, respectful, founder-to-founder tone. Under 65 words. Zero corporate jargon. "
                f"Mention you saw in their bio that they are open for collaborations and brand partnerships. "
                f"We help brands & studios scale partnerships and customer acquisition directly through automated outreach and high-converting web funnels. "
                f"Ask if they're open to seeing a quick 60-second walkthrough or discussing a partnership."
            )
            fallback_subject = f"Quick question re: collaboration with {biz_name}"
            fallback_body = (
                f"Hi {first_name or 'there'},\n\n"
                f"I came across your {platform_name} page ({biz_name}) and saw in your bio that you're open for collaborations.\n\n"
                f"We built an automated acquisition system that helps brands and studios land verified partnerships and clients directly on autopilot.\n\n"
                f"Would you be open to taking a look at a quick 60-second walkthrough or discussing partnering up?\n\n"
                f"Best regards,\nJoshua Caleb\nFixhubtech"
            )
        else:
            research = lead.research_summary or {}
            opps = research.get("opportunitiesDetected") or []
            observed_gap = opps[0] if opps else ""
            gap_clause = f"Observed gap: {observed_gap}. " if observed_gap else ""
            prompt = (
                f"Write a genuinely human, ultra-short curiosity-first cold email (under 40 words!) to the owner of {biz_name} ({niche} in {city_loc or 'their area'}). "
                f"Sender is Joshua Caleb. {gap_clause}"
                f"MUST feel like a quick 1-to-1 text from a real person — start with '{opening_line}'. "
                f"STRICTLY FORBIDDEN: pitching services, mentioning 'AI', 'web design packages', 'digital presence', or generic clichés like 'attract more customers'. "
                f"Goal: get them curious enough to reply 'yes' so we can share the specific website + social/WhatsApp customer-engagement idea."
            )
            fallback_subject = f"Quick question about {biz_name}"
            fallback_body = (
                f"{opening_line}\n\n"
                f"{'I noticed ' + observed_gap.lower() + ' when checking ' + biz_name + '. ' if observed_gap else 'Tried checking ' + biz_name + ' online and noticed one quick thing. '}"
                f"Wanted to check you're the right person before sharing it.\n\n"
                f"— Joshua"
            )

        try:
            gen_res = await ai.generate_outreach(
                prospect_name=first_name or biz_name,
                company_name=biz_name,
                industry=niche,
                prompt_guidelines=prompt,
            )
            subject = gen_res.get("subject") or fallback_subject
            body_text = gen_res.get("textBody") or fallback_body
        except Exception as e:
            logger.warning(f"AI generation fallback: {e}")
            subject = fallback_subject
            body_text = fallback_body

        body_html = f"<p>{body_text.replace(chr(10), '<br/>')}</p>"

        # Create EmailMessage
        idempotency_key = secrets.token_hex(16)
        email_msg = EmailMessage(
            lead_id=lead.id,
            from_email="outreach@fixhubtech.com",
            from_name="Joshua Caleb",
            reply_to_email="outreach@fixhubtech.com",
            to_email=lead.email,
            subject=subject,
            text_body=body_text,
            html_body=body_html,
            status=EmailStatus.APPROVED.value,
            is_follow_up=False,
            idempotency_key=idempotency_key,
        )
        db.add(email_msg)

        lead.crm_status = CrmStatus.CONTACTED.value
        lead.last_contacted_at = datetime.now(timezone.utc)
        await db.commit()

        # Enqueue actual delivery via ARQ
        from app.queue import get_queue
        from app.services.follow_up_service import FollowUpService
        queue = await get_queue()
        await queue.enqueue_job("send_email", email_message_id=email_msg.id)

        # Schedule intelligent follow-up attempt #1 (auto-cancelled if prospect replies, opts out, or human takes over)
        fup_svc = FollowUpService(db)
        await fup_svc.schedule_follow_up(
            lead_id=lead.id,
            channel="EMAIL",
            attempt_number=1,
            subject_hint=f"Re: {subject}",
            message_preview=runtime_cfg["followup_template"].format(
                business_name=biz_name,
                opportunity_hint="a conversion opportunity",
            ),
        )

        # Increment daily counter
        await redis.incr(f"outreach:daily_sent:{today_key}")
        await redis.expire(f"outreach:daily_sent:{today_key}", 86400 * 2)

        logger.info(f"Autopilot sent outreach to {lead.email} ({biz_name})")
        return {"status": "sent", "email": lead.email, "business": biz_name}


async def process_due_follow_ups(ctx: dict) -> dict:
    """Cron task: Execute due follow_up_tasks after checking suppression, reply, and human-takeover guards."""
    from app.enums import FollowUpStatus
    from app.models.follow_up import FollowUpTask
    from app.services.follow_up_service import FollowUpService

    now_utc = datetime.now(timezone.utc)
    processed = 0
    skipped = 0

    async with async_session_factory() as db:
        fup = FollowUpService(db)
        rules = await fup.get_rules()
        due_rows = (
            await db.execute(
                select(FollowUpTask)
                .where(
                    and_(
                        FollowUpTask.status == FollowUpStatus.PENDING.value,
                        FollowUpTask.scheduled_at <= now_utc,
                    )
                )
                .order_by(FollowUpTask.scheduled_at.asc())
                .limit(5)
            )
        ).scalars().all()

        for task in due_rows:
            eligible, cancel_status, reason = await fup.check_task_eligibility(task)
            if not eligible:
                task.status = cancel_status or FollowUpStatus.FAILED.value
                task.outcome = reason
                await db.commit()
                skipped += 1
                continue

            lead = (await db.execute(select(Lead).where(Lead.id == task.lead_id))).scalar_one_or_none()
            if not lead or not lead.email:
                task.status = FollowUpStatus.FAILED.value
                task.outcome = "Missing destination email"
                await db.commit()
                skipped += 1
                continue

            biz_name = lead.business_name or "there"
            research = lead.research_summary or {}
            opps = research.get("opportunitiesDetected") or []
            opp_hint = opps[0].lower() if opps else "a digital opportunity to convert more direct customers"
            body_text = task.message_preview or (
                f"Hi {lead.first_name or 'there'},\n\n"
                f"Nice! I came across {biz_name} and noticed {opp_hint}. Would you be open to a quick idea?\n\n"
                f"Best,\nJoshua Caleb\nFixHubTech"
            )

            email_msg = EmailMessage(
                lead_id=lead.id,
                from_email="outreach@fixhubtech.com",
                from_name="Joshua Caleb",
                reply_to_email="outreach@fixhubtech.com",
                to_email=lead.email,
                subject=task.subject_hint or f"Re: Quick question about {biz_name}",
                text_body=body_text,
                html_body=f"<p>{body_text.replace(chr(10), '<br/>')}</p>",
                status=EmailStatus.APPROVED.value,
                is_follow_up=True,
                idempotency_key=secrets.token_hex(16),
            )
            db.add(email_msg)
            lead.last_contacted_at = now_utc
            lead.crm_status = CrmStatus.FOLLOW_UP.value
            task.status = FollowUpStatus.SENT.value
            task.sent_at = now_utc
            task.outcome = f"Follow-up #{task.attempt_number} dispatched"
            await db.commit()

            from app.queue import get_queue
            queue = await get_queue()
            await queue.enqueue_job("send_email", email_message_id=email_msg.id)
            processed += 1

            # Schedule next attempt if below max_attempts
            if task.attempt_number < rules["maxAttempts"]:
                await fup.schedule_follow_up(
                    lead_id=lead.id,
                    conversation_id=task.conversation_id,
                    channel=task.channel,
                    attempt_number=task.attempt_number + 1,
                    delay_days=rules["delayDays"],
                    subject_hint=task.subject_hint,
                )

    return {"processed": processed, "skipped": skipped}


async def send_daily_lead_report(ctx: dict) -> dict:
    """Cron task: Dispatch daily Shaliach discovery & pipeline digest to Telegram."""
    now_utc = datetime.now(timezone.utc)
    today_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    async with async_session_factory() as db:
        total_leads = (await db.execute(select(func.count(Lead.id)))).scalar() or 0
        new_today = (
            await db.execute(select(func.count(Lead.id)).where(Lead.created_at >= today_start))
        ).scalar() or 0
        sent_today = (
            await db.execute(select(func.count(EmailMessage.id)).where(EmailMessage.created_at >= today_start))
        ).scalar() or 0
        replies_today = (
            await db.execute(select(func.count(InboundMessage.id)).where(InboundMessage.received_at >= today_start))
        ).scalar() or 0
        interested_count = (
            await db.execute(
                select(func.count(Lead.id)).where(
                    Lead.crm_status.in_([
                        CrmStatus.INTERESTED.value,
                        CrmStatus.NEGOTIATION.value,
                        CrmStatus.PROPOSAL_SENT.value,
                        CrmStatus.MEETING_REQUESTED.value,
                    ])
                )
            )
        ).scalar() or 0

    await get_telegram_service().notify_daily_digest(
        total_leads=total_leads,
        new_leads_today=new_today,
        sent_today=sent_today,
        replies_today=replies_today,
        interested_count=interested_count,
    )
    return {"sent": True, "totalLeads": total_leads, "newToday": new_today}



async def telegram_bot_listener_loop():
    """Background long-polling loop to allow controlling Shaliach directly from Telegram."""
    settings = get_settings()
    token = settings.telegram_token
    chat_id = settings.TELEGRAM_CHAT_ID

    if not token or not chat_id:
        logger.info("Telegram bot listener disabled: token or chat_id not configured.")
        return

    logger.info("Starting Telegram interactive bot listener...")
    base_url = f"https://api.telegram.org/bot{token}"
    offset = 0

    while True:
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.get(
                    f"{base_url}/getUpdates",
                    params={"offset": offset, "timeout": 20},
                )
                if resp.status_code != 200:
                    await asyncio.sleep(5)
                    continue

                data = resp.json()
                for update in data.get("result", []):
                    offset = update["update_id"] + 1
                    msg = update.get("message")
                    if not msg:
                        continue

                    sender_id = str(msg.get("chat", {}).get("id"))
                    # Security: Only respond to authorized user
                    if sender_id != str(chat_id):
                        logger.warning(f"Ignored unauthorized message from chat_id {sender_id}")
                        continue

                    text = (msg.get("text") or "").strip()
                    await _handle_telegram_command(text, client, base_url, chat_id)

        except asyncio.CancelledError:
            logger.info("Telegram listener cancelled.")
            break
        except Exception as e:
            logger.warning(f"Error in Telegram listener loop: {e}")
            await asyncio.sleep(5)


async def _handle_telegram_command(text: str, client: httpx.AsyncClient, base_url: str, chat_id: str):
    """Parses and executes Telegram commands from user."""
    tg = get_telegram_service()
    redis = get_redis()
    cmd = text.lower().strip()

    if cmd in ("/start", "/help"):
        help_text = (
            "👋 <b>Welcome to Shaliach Autopilot Cockpit!</b>\n\n"
            "Here are your commands:\n"
            "📊 <b>/stats</b> — Pipeline stats & today's summary\n"
            "🔎 <b>/find &lt;niche&gt; in &lt;city&gt;</b> — Hunt B2B leads (e.g. <code>/find roofing in Dallas 10</code>)\n"
            "📱 <b>/social &lt;niche&gt; [platform]</b> — Hunt social collab leads (e.g. <code>/social podcast tiktok</code>)\n"
            "🚀 <b>/drip</b> — Trigger 1 safe agency email now\n"
            "📨 <b>/socialdrip</b> — Trigger 1 safe creator collab email now\n"
            "⏸️ <b>/pause</b> — Pause automated outreach\n"
            "▶️ <b>/resume</b> — Resume automated outreach\n"
            "🟢 <b>/ping</b> — Check server liveness\n"
        )
        await tg.send_message(help_text)

    elif cmd == "/ping":
        await tg.send_message("🏓 <b>Pong!</b> VPS server and worker are fully active.")

    elif cmd == "/pause":
        await redis.set("autopilot:drip:paused", "1")
        await redis.set("autopilot:discovery:paused", "1")
        await redis.set("autopilot:social:paused", "1")
        await tg.send_message("⏸️ <b>Autopilot Paused.</b> Outreach and lead discovery are on hold.")

    elif cmd == "/resume":
        await redis.delete("autopilot:drip:paused")
        await redis.delete("autopilot:discovery:paused")
        await redis.delete("autopilot:social:paused")
        await tg.send_message("▶️ <b>Autopilot Resumed.</b> Discovery and human-paced drip are running.")

    elif cmd == "/stats":
        async with async_session_factory() as db:
            total_leads = (await db.execute(select(func.count(Lead.id)))).scalar() or 0
            social_leads = (await db.execute(select(func.count(Lead.id)).where(Lead.source.like("social_collab_%")))).scalar() or 0
            contacted = (await db.execute(select(func.count(Lead.id)).where(Lead.crm_status == CrmStatus.CONTACTED.value))).scalar() or 0
            follow_ups = (await db.execute(select(func.count(EmailMessage.id)).where(EmailMessage.is_follow_up == True))).scalar() or 0
            replied = (await db.execute(select(func.count(Lead.id)).where(Lead.crm_status == CrmStatus.REPLIED.value))).scalar() or 0
            interested = (await db.execute(select(func.count(Lead.id)).where(Lead.crm_status.in_(["INTERESTED", "MEETING_REQUESTED", "QUALIFIED"])))).scalar() or 0

            today_key = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            sent_today = int(await redis.get(f"outreach:daily_sent:{today_key}") or 0)
            social_sent_today = int(await redis.get(f"social_outreach:daily_sent:{today_key}") or 0)

            stats_msg = (
                f"📊 <b>CURRENT PIPELINE STATS</b>\n\n"
                f"👥 <b>Total Leads:</b> {total_leads}\n"
                f"📱 <b>Social Collab Accounts:</b> {social_leads}\n"
                f"✉️ <b>Initial Outreach:</b> {contacted}\n"
                f"🔁 <b>Follow-Ups Sent:</b> {follow_ups}\n"
                f"💬 <b>Replies Received:</b> {replied}\n"
                f"🔥 <b>Hot/Interested:</b> {interested}\n"
                f"📤 <b>Agency Drip Today:</b> {sent_today}/40\n"
                f"📨 <b>Social Drip Today:</b> {social_sent_today}/25\n"
            )
            await tg.send_message(stats_msg)

    elif cmd == "/drip":
        await tg.send_message("🚀 <i>Triggering safe drip outreach task...</i>")
        res = await auto_drip_outreach({})
        status = res.get("status")
        if status == "sent":
            await tg.send_message(f"✅ Sent email to <b>{html.escape(res.get('business', ''))}</b> ({res.get('email')})")
        else:
            await tg.send_message(f"ℹ️ Drip result: <code>{status}</code>")

    elif cmd == "/socialdrip":
        await tg.send_message("📨 <i>Triggering safe social collab outreach task...</i>")
        from .social_collab import auto_drip_social_outreach
        res = await auto_drip_social_outreach({})
        status = res.get("status")
        if status == "sent":
            await tg.send_message(f"✅ Sent collab email to <b>{html.escape(res.get('handle', ''))}</b> ({res.get('email')}) on {res.get('platform')}")
        else:
            await tg.send_message(f"ℹ️ Social drip result: <code>{status}</code>")

    elif cmd.startswith("/social"):
        raw = text[7:].strip()
        if not raw:
            await tg.send_message(
                "⚠️ Usage: <code>/social &lt;niche&gt; [platform]</code>\n\n"
                "Platforms: <code>instagram</code>, <code>tiktok</code>, <code>twitter</code>, <code>youtube</code>, <code>linkedin</code>, or <code>all</code>\n"
                "Example: <code>/social podcast tiktok</code> or <code>/social creative studio instagram</code>"
            )
            return

        parts = raw.split()
        if len(parts) > 1 and parts[-1].lower() in ["instagram", "tiktok", "twitter", "youtube", "linkedin", "all"]:
            plat = parts[-1].lower()
            niche = " ".join(parts[:-1]).strip()
        else:
            plat = "all"
            niche = raw

        from app.services.social_scraper import SocialScraperService
        await tg.send_message(f"🔎 <i>Scanning {plat.title()} for '{niche}' collab accounts with direct emails... This takes ~15 seconds.</i>")
        async with async_session_factory() as db:
            scraper = SocialScraperService(db=db)
            result = await scraper.discover_social_leads(niche=niche, platform_key=plat, limit=10, save_to_db=True)
            leads = result.get("leads", [])

        if not leads:
            await tg.send_message(f"❌ No verified collab emails found for '{niche}' on {plat.title()}. Try another niche or platform.")
        else:
            await tg.notify_social_leads_discovered(platform=plat, niche=niche, count=len(leads), sample_leads=leads[:5])

    elif cmd.startswith("/find"):
        # Format: /find <niche> in <location> [limit] or /find <niche> <location>
        raw = text[5:].strip()
        if not raw:
            await tg.send_message("⚠️ Usage: <code>/find &lt;niche&gt; in &lt;city&gt; [limit]</code>\nExample: <code>/find roofing in Dallas 10</code>")
            return

        match = re.search(r"^(.*?)\s+in\s+(.*?)(?:\s+(\d+))?$", raw, re.IGNORECASE)
        if match:
            niche = match.group(1).strip()
            loc = match.group(2).strip()
            limit = int(match.group(3) or 10)
        else:
            parts = raw.split()
            niche = parts[0]
            loc = " ".join(parts[1:]) if len(parts) > 1 else "Boston, MA"
            limit = 10

        await tg.send_message(f"🔎 <i>Searching verified leads for '{niche}' in '{loc}'... This takes ~20 seconds.</i>")
        async with async_session_factory() as db:
            finder = LeadFinderService(db=db)
            result = await finder.discover_leads(niche=niche, location=loc, limit=limit, save_to_db=True)
            leads = result.get("leads", [])

        if not leads:
            await tg.send_message(f"❌ No verified email contacts found for '{niche}' in '{loc}'. Try another niche or city.")
        else:
            await tg.notify_leads_discovered(niche=niche, location=loc, count=len(leads), sample_leads=leads[:5])
