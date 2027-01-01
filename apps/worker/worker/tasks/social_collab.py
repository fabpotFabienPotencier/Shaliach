"""
Shaliach AI — Multi-Platform Social Business Discovery & Outreach Worker.
Targets real operating businesses on Instagram, TikTok, Twitter/X, YouTube, and LinkedIn
(restaurants, lounges, hotels, salons, clinics, real estate, boutiques, car dealers)
with short, curiosity-first outreach for websites + automated WhatsApp/social customer systems.
"""

import asyncio
from datetime import datetime, timezone, timedelta
import html
import logging
import secrets
from sqlalchemy import select, and_

from app.config import get_settings
from app.database import async_session_factory
from app.redis_client import get_redis
from app.models.lead import Lead
from app.models.email import EmailMessage
from app.models.sender_profile import SenderProfile
from app.enums import ValidationStatus, CrmStatus, EmailStatus
from app.services.social_scraper import SocialScraperService, SOCIAL_PLATFORMS
from app.services.telegram_service import get_telegram_service
from ..ai_provider import GroqAiProvider

logger = logging.getLogger("shaliach.worker.social_collab")

SOCIAL_NICHES = [
    # High-cashflow local & global businesses active on social media
    "restaurant",
    "fine dining restaurant",
    "lounge bar",
    "hotel resort",
    "private clinic",
    "dental clinic",
    "med spa",
    "beauty salon",
    "real estate agency",
    "event center",
    "luxury boutique",
    "car dealership",
    "catering bakery",
    "fitness gym",
    "interior design studio",
    "travel agency",
]

SOCIAL_LOCATIONS = [
    "Lagos, Nigeria",
    "Abuja, Nigeria",
    "Port Harcourt, Nigeria",
    "Enugu, Nigeria",
    "London, United Kingdom",
    "Dubai, United Arab Emirates",
    "Austin, United States",
    "Miami, United States",
    "Toronto, Canada",
]

PLATFORM_KEYS = ["instagram", "tiktok", "twitter", "linkedin", "youtube"]


async def auto_discover_social_leads(ctx: dict) -> dict:
    """Scheduled task: Discovers fresh collab leads across rotating social platforms with deep page offsets."""
    redis = get_redis()
    is_paused = await redis.get("autopilot:social:paused")
    if is_paused:
        logger.info("Social collab discovery is paused.")
        return {"status": "paused"}

    # Rotate through platforms, niches, and priority cities
    idx = int(await redis.get("autopilot:social_rotation_idx") or 0)
    platform = PLATFORM_KEYS[idx % len(PLATFORM_KEYS)]
    niche = SOCIAL_NICHES[(idx // len(PLATFORM_KEYS)) % len(SOCIAL_NICHES)]
    location = SOCIAL_LOCATIONS[(idx // (len(PLATFORM_KEYS) * 2)) % len(SOCIAL_LOCATIONS)]
    await redis.set("autopilot:social_rotation_idx", str(idx + 1))

    # Deep pagination tracking: advance 1 to 8 so we continuously find brand-new businesses
    page_key = f"autopilot:social_biz_page:{platform}:{niche.replace(' ', '_')}"
    current_page = int(await redis.get(page_key) or 1)
    if current_page > 8:
        current_page = 1
    await redis.set(page_key, str(current_page + 1))

    logger.info(f"Social Business Scraper running for platform='{platform}', niche='{niche}', location='{location}', page={current_page}")

    async with async_session_factory() as db:
        scraper = SocialScraperService(db=db)
        result = await scraper.discover_social_leads(
            niche=niche,
            platform_key=platform,
            limit=8,
            save_to_db=True,
            page=current_page,
            location=location,
        )

        leads = result.get("leads", [])
        if leads:
            tg = get_telegram_service()
            await tg.notify_social_leads_discovered(
                platform=platform,
                niche=niche,
                count=len(leads),
                sample_leads=leads[:4],
            )

    return {"status": "completed", "platform": platform, "niche": niche, "page": current_page, "found": len(leads)}


async def auto_drip_social_outreach(ctx: dict) -> dict:
    """Sends 1 safe, hyper-personalized collaboration email to a verified social creator."""
    redis = get_redis()
    is_paused = await redis.get("autopilot:social_drip:paused")
    if is_paused:
        logger.info("Social drip outreach is paused.")
        return {"status": "paused"}

    # Daily quota check (max 25 social emails/day keeps Resend free tier 100% clean and healthy)
    today_key = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    daily_count = int(await redis.get(f"social_outreach:daily_sent:{today_key}") or 0)
    if daily_count >= 25:
        logger.info(f"Daily social outreach limit reached ({daily_count}/25).")
        return {"status": "daily_limit_reached", "sentToday": daily_count}

    async with async_session_factory() as db:
        settings = get_settings()
        sp_stmt = select(SenderProfile).where(SenderProfile.is_default == True)
        sender_profile = (await db.execute(sp_stmt)).scalar_one_or_none()

        from_email = sender_profile.from_email if (sender_profile and sender_profile.from_email) else settings.RESEND_FROM_EMAIL
        from_name = sender_profile.from_name if (sender_profile and sender_profile.from_name) else "Joshua Caleb"
        reply_to_email = sender_profile.reply_to_email if (sender_profile and sender_profile.reply_to_email) else settings.RESEND_REPLY_TO

        # 1. PRIORITY: Check if any contacted social lead is due for a 3-day follow-up bump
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
                    Lead.source.like("social_biz_%"),
                    Lead.email.is_not(None),
                    Lead.crm_status == CrmStatus.CONTACTED.value,
                    Lead.last_contacted_at <= three_days_ago,
                    Lead.last_contacted_at >= fourteen_days_ago,
                    Lead.last_reply_at.is_(None),
                    EmailMessage.id.is_(None),
                )
            )
            .order_by(Lead.last_contacted_at.asc())
            .limit(1)
        )
        followup_lead = (await db.execute(follow_up_stmt)).scalar_one_or_none()

        if followup_lead:
            biz_name = followup_lead.business_name or "your team"
            platform_part = (followup_lead.source or "social_biz_instagram").replace("social_biz_", "").title()
            research = followup_lead.research_summary or {}
            opps = research.get("opportunitiesDetected") or []
            opp_hint = opps[0] if opps else "turning social media DMs into instant orders & bookings automatically"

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
            bump_prompt = (
                f"Write a natural, human 2-sentence follow-up email to the owner of {biz_name} (found on {platform_part}). "
                f"Sender is {from_name} (FixHubTech). Under 40 words. Zero corporate buzzwords, no hard pitch. "
                f"Reference that we checked out their {platform_part} page and spotted a simple way to handle customer inquiries/bookings automatically ({opp_hint}). "
                f"Ask if they'd like a quick 30-second idea."
            )
            default_bump = (
                f"Hi,\n\n"
                f"Just bumping this quickly — I noticed {biz_name} on {platform_part} {opp_hint}.\n\n"
                f"Worth sharing a quick idea on turning more of those DMs into booked customers automatically?\n\n"
                f"— {from_name}"
            )

            try:
                gen_res = await ai.generate_outreach(
                    prospect_name=biz_name,
                    company_name=biz_name,
                    industry=followup_lead.category or "Business",
                    prompt_guidelines=bump_prompt,
                )
                bump_text = gen_res.get("textBody") or default_bump
            except Exception as e:
                logger.warning(f"Social follow-up AI generation fallback: {e}")
                bump_text = default_bump

            bump_html = f"<p>{bump_text.replace(chr(10), '<br/>')}</p>"

            idempotency_key = secrets.token_hex(16)
            email_msg = EmailMessage(
                lead_id=followup_lead.id,
                from_email=from_email,
                from_name=from_name,
                reply_to_email=reply_to_email,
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

            await redis.incr(f"social_outreach:daily_sent:{today_key}")
            await redis.expire(f"social_outreach:daily_sent:{today_key}", 86400 * 2)

            # Notify Telegram
            tg = get_telegram_service()
            esc_biz = html.escape(biz_name)
            esc_email = html.escape(followup_lead.email)
            esc_platform = html.escape(platform_part)
            await tg.send_message(
                f"🔁 <b>SOCIAL BUSINESS FOLLOW-UP SENT</b>\n\n"
                f"🏢 <b>Business:</b> {esc_biz} ({esc_platform})\n"
                f"📧 <b>Email:</b> <code>{esc_email}</code>\n"
                f"📌 <b>Subject:</b> {html.escape(follow_subject)}\n"
            )

            logger.info(f"Sent social business follow-up to {followup_lead.email} ({biz_name} on {platform_part})")
            return {"status": "follow_up_sent", "email": followup_lead.email, "business": biz_name, "platform": platform_part}

        # 2. If no follow-up is due, proceed with fresh uncontacted social BUSINESS lead (email required for email drip)
        stmt = (
            select(Lead)
            .where(
                and_(
                    Lead.source.like("social_biz_%"),
                    Lead.email.is_not(None),
                    Lead.validation_status.in_([ValidationStatus.VALID.value, ValidationStatus.RISKY.value]),
                    Lead.crm_status.in_([CrmStatus.IMPORTED.value, CrmStatus.RESEARCHED.value, CrmStatus.QUALIFIED.value]),
                    Lead.last_contacted_at.is_(None),
                )
            )
            .order_by(Lead.created_at.desc())
            .limit(1)
        )
        lead = (await db.execute(stmt)).scalar_one_or_none()
        if not lead:
            return {"status": "no_pending_social_leads"}

        # Extract business metadata
        biz_name = lead.business_name or "your business"
        platform_part = (lead.source or "social_biz_instagram").replace("social_biz_", "").title()
        niche = lead.category or "local business"
        research = lead.research_summary or {}
        opps = research.get("opportunitiesDetected") or []
        opp_hint = opps[0] if opps else "turning social media DMs into instant orders & bookings"
        bio_notes = lead.notes or ""

        # Curiosity-first outreach: ZERO pitch, ZERO commission collab wording, sounds like a real human owner-to-owner check-in
        ai = GroqAiProvider()
        prompt = (
            f"Write an ultra-short, natural curiosity-first email (under 35 words!) to the owner of {biz_name} ({niche}, found on {platform_part}). "
            f"Context from their bio: {bio_notes[:180]}. Observation: {opp_hint}. "
            f"Sender is {from_name}. "
            f"RULES: Do NOT pitch services, do NOT mention AI, pricing, or 'web design packages', do NOT use clichés like 'I came across your business and noticed you could attract more customers'. "
            f"Just ask a warm, genuine 1-2 sentence question confirming they run {biz_name} and mentioning you spotted something small on their {platform_part} customer/booking flow."
        )

        default_subject = f"Quick question about {biz_name}"
        default_body = (
            f"Hi — just curious, are you the owner of {biz_name}?\n\n"
            f"Was checking your {platform_part} page and noticed a small thing with how customers order/reach out. Wanted to check before sending over a quick thought.\n\n"
            f"— {from_name}"
        )

        try:
            gen_res = await ai.generate_outreach(
                prospect_name=biz_name,
                company_name=biz_name,
                industry=niche,
                prompt_guidelines=prompt,
            )
            subject = gen_res.get("subject") or default_subject
            body_text = gen_res.get("textBody") or default_body
        except Exception as e:
            logger.warning(f"Social AI generation fallback: {e}")
            subject = default_subject
            body_text = default_body

        body_html = f"<p>{body_text.replace(chr(10), '<br/>')}</p>"

        # Create and queue EmailMessage
        idempotency_key = secrets.token_hex(16)
        email_msg = EmailMessage(
            lead_id=lead.id,
            from_email=from_email,
            from_name=from_name,
            reply_to_email=reply_to_email,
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

        from app.queue import get_queue
        queue = await get_queue()
        await queue.enqueue_job("send_email", email_message_id=email_msg.id)

        await redis.incr(f"social_outreach:daily_sent:{today_key}")
        await redis.expire(f"social_outreach:daily_sent:{today_key}", 86400 * 2)

        # Notify Telegram
        tg = get_telegram_service()
        esc_biz = html.escape(biz_name)
        esc_email = html.escape(lead.email)
        esc_platform = html.escape(platform_part)
        await tg.send_message(
            f"📨 <b>SOCIAL BUSINESS OUTREACH SENT</b>\n\n"
            f"🏢 <b>Business:</b> {esc_biz} ({esc_platform})\n"
            f"📧 <b>Email:</b> <code>{esc_email}</code>\n"
            f"📌 <b>Subject:</b> {html.escape(subject)}\n"
        )

        logger.info(f"Sent social business outreach to {lead.email} ({biz_name} on {platform_part})")
        return {"status": "sent", "email": lead.email, "business": biz_name, "platform": platform_part}
