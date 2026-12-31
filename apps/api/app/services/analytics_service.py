"""Analytics service — Full multi-channel & sales pipeline intelligence."""

import logging
from sqlalchemy import select, func, desc
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..models.email import EmailMessage
from ..models.conversation import InboundMessage, WhatsAppMessage
from ..models.call_record import CallRecord
from ..models.revenue import RevenueEntry
from ..models.lead import Lead
from ..models.campaign import Campaign
from ..enums import CrmStatus

logger = logging.getLogger("shaliach.analytics")


class AnalyticsService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_performance_metrics(self) -> dict:
        # Lead discovery & qualification funnel
        discovered_count = (await self.db.execute(select(func.count(Lead.id)))).scalar() or 0
        researched_count = (
            await self.db.execute(select(func.count(Lead.id)).where(Lead.researched_at.is_not(None)))
        ).scalar() or 0
        qualified_count = (
            await self.db.execute(
                select(func.count(Lead.id)).where(
                    (Lead.priority.in_(["HIGH", "MEDIUM"]))
                    | (
                        Lead.crm_status.in_([
                            CrmStatus.QUALIFIED.value,
                            CrmStatus.OUTREACH_ELIGIBLE.value,
                            CrmStatus.INTERESTED.value,
                            CrmStatus.NEGOTIATION.value,
                            CrmStatus.PROPOSAL_SENT.value,
                            CrmStatus.WON.value,
                        ])
                    )
                )
            )
        ).scalar() or 0
        interested_count = (
            await self.db.execute(
                select(func.count(Lead.id)).where(
                    Lead.crm_status.in_([
                        CrmStatus.INTERESTED.value,
                        CrmStatus.MEETING_REQUESTED.value,
                        CrmStatus.NEGOTIATION.value,
                    ])
                )
            )
        ).scalar() or 0
        proposals_sent = (
            await self.db.execute(
                select(func.count(Lead.id)).where(Lead.crm_status == CrmStatus.PROPOSAL_SENT.value)
            )
        ).scalar() or 0
        deals_won = (
            await self.db.execute(select(func.count(Lead.id)).where(Lead.crm_status == CrmStatus.WON.value))
        ).scalar() or 0

        # Email delivery metrics
        total_sends = (
            await self.db.execute(
                select(func.count(EmailMessage.id)).where(
                    EmailMessage.status.in_(["SENT", "DELIVERED", "REPLIED", "BOUNCED"])
                )
            )
        ).scalar() or 0
        total_delivered = (
            await self.db.execute(
                select(func.count(EmailMessage.id)).where(
                    EmailMessage.status.in_(["DELIVERED", "REPLIED"])
                )
            )
        ).scalar() or 0
        total_bounces = (
            await self.db.execute(
                select(func.count(EmailMessage.id)).where(EmailMessage.status == "BOUNCED")
            )
        ).scalar() or 0
        total_complaints = (
            await self.db.execute(
                select(func.count(EmailMessage.id)).where(EmailMessage.status == "COMPLAINED")
            )
        ).scalar() or 0
        email_replies = (await self.db.execute(select(func.count(InboundMessage.id)))).scalar() or 0

        # WhatsApp & Calling metrics
        wa_sent = (
            await self.db.execute(select(func.count(WhatsAppMessage.id)).where(WhatsAppMessage.direction == "OUTBOUND"))
        ).scalar() or 0
        wa_delivered = (
            await self.db.execute(
                select(func.count(WhatsAppMessage.id)).where(
                    WhatsAppMessage.direction == "OUTBOUND",
                    WhatsAppMessage.status.in_(["delivered", "read"]),
                )
            )
        ).scalar() or 0
        wa_replies = (
            await self.db.execute(select(func.count(WhatsAppMessage.id)).where(WhatsAppMessage.direction == "INBOUND"))
        ).scalar() or 0
        total_calls = (await self.db.execute(select(func.count(CallRecord.id)))).scalar() or 0

        # Revenue: distinguish Estimated Opportunity Value vs Actual Recorded Revenue
        estimated_pipeline_dec = (
            await self.db.execute(select(func.coalesce(func.sum(Lead.expected_revenue), 0)))
        ).scalar() or 0
        confirmed_revenue_dec = (
            await self.db.execute(select(func.coalesce(func.sum(RevenueEntry.amount), 0)))
        ).scalar() or 0

        outreach_attempts = total_sends + wa_sent
        delivered_messages = total_delivered + wa_delivered
        total_replies = email_replies + wa_replies

        delivery_rate = (delivered_messages / outreach_attempts * 100) if outreach_attempts > 0 else 0.0
        bounce_rate = (total_bounces / total_sends * 100) if total_sends > 0 else 0.0
        reply_rate = (total_replies / delivered_messages * 100) if delivered_messages > 0 else 0.0
        win_conversion_rate = (deals_won / outreach_attempts * 100) if outreach_attempts > 0 else 0.0

        return {
            "totals": {
                "discovered": discovered_count,
                "researched": researched_count,
                "qualified": qualified_count,
                "outreachAttempts": outreach_attempts,
                "sent": total_sends,
                "delivered": delivered_messages,
                "bounced": total_bounces,
                "complained": total_complaints,
                "replied": total_replies,
                "interested": interested_count,
                "proposalsSent": proposals_sent,
                "dealsWon": deals_won,
                "estimatedOpportunityValue": float(estimated_pipeline_dec),
                "revenue": float(confirmed_revenue_dec),
                "callsTotal": total_calls,
            },
            "rates": {
                "deliveryRate": round(delivery_rate, 1),
                "bounceRate": round(bounce_rate, 1),
                "replyRate": round(reply_rate, 1),
                "conversionRate": round(win_conversion_rate, 2),
            },
        }

    async def get_breakdowns(self) -> dict:
        cat_rows = (
            await self.db.execute(
                select(Lead.category, func.count(Lead.id).label("count"))
                .where(Lead.category.isnot(None))
                .group_by(Lead.category)
                .order_by(desc("count"))
                .limit(10)
            )
        ).all()

        country_rows = (
            await self.db.execute(
                select(Lead.country, func.count(Lead.id).label("count"))
                .where(Lead.country.isnot(None))
                .group_by(Lead.country)
                .order_by(desc("count"))
                .limit(10)
            )
        ).all()

        city_rows = (
            await self.db.execute(
                select(Lead.city, Lead.country, func.count(Lead.id).label("count"))
                .where(Lead.city.isnot(None))
                .group_by(Lead.city, Lead.country)
                .order_by(desc("count"))
                .limit(10)
            )
        ).all()

        # Channel performance
        email_sent = (await self.db.execute(select(func.count(EmailMessage.id)))).scalar() or 0
        email_replied = (await self.db.execute(select(func.count(InboundMessage.id)))).scalar() or 0
        wa_sent = (
            await self.db.execute(select(func.count(WhatsAppMessage.id)).where(WhatsAppMessage.direction == "OUTBOUND"))
        ).scalar() or 0
        wa_replied = (
            await self.db.execute(select(func.count(WhatsAppMessage.id)).where(WhatsAppMessage.direction == "INBOUND"))
        ).scalar() or 0
        calls_total = (await self.db.execute(select(func.count(CallRecord.id)))).scalar() or 0
        calls_completed = (
            await self.db.execute(select(func.count(CallRecord.id)).where(CallRecord.status == "COMPLETED"))
        ).scalar() or 0

        camp_rows = (
            await self.db.execute(
                select(Campaign)
                .options(selectinload(Campaign.recipients))
                .order_by(desc(Campaign.created_at))
                .limit(10)
            )
        ).scalars().all()

        campaigns = [
            {
                "id": c.id,
                "name": c.name,
                "status": c.status,
                "createdAt": c.created_at.isoformat() if c.created_at else None,
                "_count": {"recipients": len(c.recipients) if c.recipients else 0},
            }
            for c in camp_rows
        ]

        return {
            "categories": [{"category": r[0] or "Uncategorized", "count": r[1]} for r in cat_rows],
            "countries": [{"country": r[0] or "Unknown", "count": r[1]} for r in country_rows],
            "cities": [{"location": ", ".join(filter(None, [r[0], r[1]])), "count": r[2]} for r in city_rows],
            "channels": [
                {"channel": "Email (Resend)", "attempts": email_sent, "responses": email_replied},
                {"channel": "WhatsApp Cloud API", "attempts": wa_sent, "responses": wa_replied},
                {"channel": "WhatsApp Voice Calls", "attempts": calls_total, "responses": calls_completed},
            ],
            "campaigns": campaigns,
        }
