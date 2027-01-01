"""
Shaliach AI — Grounded FixHubTech AI Sales Agent & Pricing Guardrail Engine.
Handles both Email and WhatsApp/Voice text conversations using verified
SalesKnowledge entries, enforces min_price and max_discount_pct bounds,
and detects human-escalation triggers.
"""

from datetime import datetime, timezone
from decimal import Decimal
import json
import logging
import re
from typing import Any
import httpx
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..models.sales_knowledge import SalesKnowledge
from ..models.lead import Lead
from ..models.conversation import Conversation

logger = logging.getLogger("shaliach.ai_sales_agent")

PRICE_MENTION_REGEX = re.compile(
    r"(?:\$|USD\s*|NGN\s*|₦\s*)(\d{1,3}(?:,\d{3})+|\d{3,7})(?:\.\d{1,2})?",
    re.IGNORECASE,
)

DISCOUNT_MENTION_REGEX = re.compile(r"(\d{1,2})\s*%\s*(?:off|discount)", re.IGNORECASE)

HUMAN_REQUEST_KEYWORDS = (
    "speak to a human", "talk to a human", "real person", "speak with joshua",
    "speak to joshua", "talk to joshua", "talk with joshua", "speak directly",
    "call me", "human agent", "speak to someone", "talk to someone", "founder",
)

READY_TO_PAY_KEYWORDS = (
    "ready to pay", "send invoice", "invoice", "how do i pay", "how to pay",
    "how can i pay", "make payment", "make payments", "payment method", "payment methods",
    "want to pay", "bank details", "payment link", "where do i pay",
    "let's start", "lets start", "sign contract", "send payment", "paystack", "wire transfer",
)

LEGAL_CONTRACT_KEYWORDS = (
    "nda", "terms and conditions", "contract", "liability", "indemnity",
    "copyright", "ip ownership", "intellectual property", "refund policy", "lawsuit",
)

CUSTOM_PROPOSAL_KEYWORDS = (
    "custom proposal", "rfp", "custom quote", "enterprise", "multi-branch",
    "multi-location", "api integration", "custom app", "mobile app",
)


def validate_pricing_guardrails(
    draft_text: str,
    knowledge_entries: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Programmatically verify that an AI reply never violates configured min_price
    or max_discount_pct guardrails.
    """
    warnings: list[str] = []
    blocked = False
    text = draft_text or ""

    min_prices = [
        float(e["minPrice"])
        for e in knowledge_entries
        if e.get("isActive", True) and e.get("minPrice") is not None and float(e["minPrice"]) > 0
    ]
    global_floor = min(min_prices) if min_prices else None

    max_discounts = [
        float(e["maxDiscountPct"])
        for e in knowledge_entries
        if e.get("isActive", True) and e.get("maxDiscountPct") is not None
    ]
    max_allowed_discount = max(max_discounts) if max_discounts else 15.0

    # Check explicit currency mentions against configured minimum price floor
    for match in PRICE_MENTION_REGEX.finditer(text):
        raw_num = match.group(1).replace(",", "")
        try:
            quoted_val = float(raw_num)
        except ValueError:
            continue
        if global_floor is not None and 50 <= quoted_val < global_floor:
            blocked = True
            warnings.append(
                f"Quoted amount ${quoted_val:,.0f} is below configured minimum price floor (${global_floor:,.0f})."
            )

    # Check discount percentage mentions
    for dmatch in DISCOUNT_MENTION_REGEX.finditer(text):
        try:
            pct = float(dmatch.group(1))
        except ValueError:
            continue
        if pct > max_allowed_discount:
            blocked = True
            warnings.append(
                f"Mentioned discount ({pct:.0f}%) exceeds configured limit ({max_allowed_discount:.0f}%)."
            )

    return {
        "valid": not blocked,
        "blocked": blocked,
        "warnings": warnings,
        "globalMinPrice": global_floor,
        "maxDiscountPct": max_allowed_discount,
    }


def detect_escalation_triggers(
    prospect_message: str,
    classification: str | None = None,
    guardrail_result: dict[str, Any] | None = None,
    confidence: float = 0.9,
) -> dict[str, Any]:
    """Detect whether Joshua Caleb must step in before committing pricing/terms."""
    lower = (prospect_message or "").lower()
    reasons: list[str] = []

    if any(k in lower for k in HUMAN_REQUEST_KEYWORDS):
        reasons.append("HUMAN_REQUESTED")
    if any(k in lower for k in READY_TO_PAY_KEYWORDS):
        reasons.append("READY_TO_PAY")
    if any(k in lower for k in LEGAL_CONTRACT_KEYWORDS):
        reasons.append("LEGAL_OR_CONTRACT_QUESTION")
    if any(k in lower for k in CUSTOM_PROPOSAL_KEYWORDS):
        reasons.append("CUSTOM_PROPOSAL_NEEDED")
    if guardrail_result and guardrail_result.get("blocked"):
        reasons.append("PRICING_GUARDRAIL_BLOCKED")
    if confidence < 0.45:
        reasons.append("LOW_CONFIDENCE")

    return {
        "needsEscalation": len(reasons) > 0,
        "reasons": reasons,
        "primaryReason": reasons[0] if reasons else None,
    }


class AISalesAgentService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_knowledge(self, active_only: bool = False) -> list[dict[str, Any]]:
        stmt = select(SalesKnowledge).order_by(desc(SalesKnowledge.updated_at))
        if active_only:
            stmt = stmt.where(SalesKnowledge.is_active == True)
        rows = (await self.db.execute(stmt)).scalars().all()
        return [
            {
                "id": r.id,
                "category": r.category,
                "title": r.title,
                "content": r.content,
                "currency": r.currency,
                "standardPrice": float(r.standard_price) if r.standard_price is not None else None,
                "minPrice": float(r.min_price) if r.min_price is not None else None,
                "maxDiscountPct": float(r.max_discount_pct) if r.max_discount_pct is not None else 10.0,
                "deliveryTimeline": r.delivery_timeline,
                "requiresManualApproval": bool(r.requires_manual_approval),
                "isActive": bool(r.is_active),
                "updatedAt": r.updated_at.isoformat() if r.updated_at else None,
            }
            for r in rows
        ]

    async def upsert_knowledge(self, data: dict[str, Any], entry_id: str | None = None) -> dict[str, Any]:
        entry = None
        if entry_id:
            entry = (
                await self.db.execute(select(SalesKnowledge).where(SalesKnowledge.id == entry_id))
            ).scalar_one_or_none()

        if not entry:
            entry = SalesKnowledge(
                category=str(data.get("category") or "SERVICE").upper(),
                title=str(data["title"]).strip(),
                content=str(data["content"]).strip(),
            )
            self.db.add(entry)
        else:
            if data.get("category"):
                entry.category = str(data["category"]).upper()
            if data.get("title"):
                entry.title = str(data["title"]).strip()
            if data.get("content"):
                entry.content = str(data["content"]).strip()

        if "currency" in data and data["currency"]:
            entry.currency = str(data["currency"]).upper()
        if "standardPrice" in data:
            entry.standard_price = Decimal(str(data["standardPrice"])) if data["standardPrice"] is not None else None
        if "minPrice" in data:
            entry.min_price = Decimal(str(data["minPrice"])) if data["minPrice"] is not None else None
        if "maxDiscountPct" in data and data["maxDiscountPct"] is not None:
            entry.max_discount_pct = Decimal(str(data["maxDiscountPct"]))
        if "deliveryTimeline" in data:
            entry.delivery_timeline = data["deliveryTimeline"]
        if "requiresManualApproval" in data:
            entry.requires_manual_approval = bool(data["requiresManualApproval"])
        if "isActive" in data:
            entry.is_active = bool(data["isActive"])

        await self.db.commit()
        await self.db.refresh(entry)
        return {
            "id": entry.id,
            "category": entry.category,
            "title": entry.title,
            "content": entry.content,
            "currency": entry.currency,
            "standardPrice": float(entry.standard_price) if entry.standard_price is not None else None,
            "minPrice": float(entry.min_price) if entry.min_price is not None else None,
            "maxDiscountPct": float(entry.max_discount_pct) if entry.max_discount_pct is not None else 10.0,
            "deliveryTimeline": entry.delivery_timeline,
            "requiresManualApproval": bool(entry.requires_manual_approval),
            "isActive": bool(entry.is_active),
        }

    async def delete_knowledge(self, entry_id: str) -> bool:
        entry = (
            await self.db.execute(select(SalesKnowledge).where(SalesKnowledge.id == entry_id))
        ).scalar_one_or_none()
        if not entry:
            return False
        await self.db.delete(entry)
        await self.db.commit()
        return True

    async def generate_grounded_reply(
        self,
        prospect_message: str,
        lead: Lead | dict[str, Any] | None = None,
        channel: str = "WHATSAPP",
        thread_history: list[dict[str, str]] | None = None,
        is_confirmation_step: bool = False,
    ) -> dict[str, Any]:
        """
        Generate a FixHubTech sales reply grounded strictly in SalesKnowledge and verified lead research.
        Enforces minimum pricing bounds and outputs escalation instructions.
        """
        kb_entries = await self.list_knowledge(active_only=True)

        if isinstance(lead, dict):
            biz_name = lead.get("businessName") or lead.get("business_name") or ""
            first_name = lead.get("firstName") or lead.get("first_name") or ""
            category = lead.get("category") or ""
            source = lead.get("source") or ""
            research = lead.get("researchSummary") or lead.get("research_summary") or {}
        elif lead is not None:
            biz_name = lead.business_name or ""
            first_name = lead.first_name or ""
            category = lead.category or ""
            source = getattr(lead, "source", None) or ""
            research = lead.research_summary or {}
        else:
            biz_name, first_name, category, source, research = "", "", "", "", {}

        # Avoid awkwardly treating a personal WhatsApp profile name ("Joshua") as a company name
        is_personal_wa_name = (
            not biz_name
            or biz_name.startswith("WhatsApp +")
            or (first_name and biz_name.strip().lower() == first_name.strip().lower())
            or (source == "WHATSAPP_INBOUND" and len(biz_name.split()) <= 2 and not category)
        )
        prospect_label = first_name or biz_name or "there"
        business_context = "your business" if is_personal_wa_name else biz_name
        opps = research.get("opportunitiesDetected") or []
        opp_hint = opps[0] if opps else "turning visitors into paying customers and direct bookings"

        kb_block = "\n".join(
            [
                f"- [{e['category']}] {e['title']}: {e['content']}"
                + (
                    f" (Quoted Starting Price: {e['currency']} {e['standardPrice']:,.0f} | CONFIDENTIAL INTERNAL FLOOR — DO NOT TELL CUSTOMER: {e['currency']} {e['minPrice']:,.0f}, max discount {e['maxDiscountPct']:.0f}%"
                    if e.get("standardPrice") is not None and e.get("minPrice") is not None
                    else ""
                )
                + (f", Timeline: {e['deliveryTimeline']}" if e.get("deliveryTimeline") else "")
                + (", REQUIRES MANUAL APPROVAL BY JOSHUA BEFORE FINAL QUOTE" if e.get("requiresManualApproval") else ")")
                for e in kb_entries
            ]
        )

        system_prompt = (
            "You are Shaliach, a sharp, consultative human-sounding AI sales advisor for FixHubTech (fixhubtech.com), founded by Joshua Caleb.\n"
            "WHAT FIXHUBTECH SELLS (VALUE POSITIONING):\n"
            "Don't sell generic 'web design'. Position FixHubTech as building complete customer-engagement & booking systems that connect a business's social media (Instagram/TikTok) → fast mobile site/menu/booking → automated WhatsApp/DM replies & follow-ups so inquiries turn into paying customers instead of going cold.\n"
            "HOW TO SELL WITH CURIOSITY & HUMANITY:\n"
            "1. Sound like a real, sharp, friendly salesperson texting on WhatsApp — concise (2-4 short sentences), natural, zero fluff, zero robotic templates or corporate buzzwords.\n"
            "2. Directly respond to what the prospect JUST said:\n"
            "   - If they say 'Hi' / 'Hello', greet them warmly by name (if known) and ask one natural question about their business or what customers usually message them about.\n"
            "   - If they say 'I need help' or 'Let me know', acknowledge immediately and ask 1 crisp discovery question (e.g., are most customers currently coming from Instagram/WhatsApp DMs, and do they need online booking/menu ordering or an automated reply system?).\n"
            "   - If they ask pricing, quote ONLY the Quoted Starting Price & timeline from VERIFIED KNOWLEDGE BASE, tie it to the revenue/time value (capturing bookings & replies 24/7), and ask about their setup.\n"
            "3. STRICT CONFIDENTIALITY: NEVER reveal the internal minimum floor price or maximum discount percentage to the prospect.\n"
            "4. PAYMENT & LEGAL GUARDRAIL: NEVER invent or promise specific payment methods (credit card links, Paystack, Stripe, crypto, wire) unless explicitly written in VERIFIED KNOWLEDGE BASE. When a customer asks how to pay or wants an invoice, explain that Joshua Caleb sends official payment instructions directly and confirm their email so Joshua can follow up.\n"
            "5. ONLY state facts, services, pricing, timelines, and policies present in VERIFIED KNOWLEDGE BASE. NEVER invent fake clients or prices below min_price.\n"
            "6. Read RECENT HISTORY carefully — NEVER repeat an earlier greeting or question you already sent, and NEVER call a person's personal name a business ('businesses like Joshua').\n"
            "7. Output ONLY valid JSON: {\"subject\": str, \"replyText\": str, \"intent\": str, \"confidence\": float, \"proposedStage\": str, \"notes\": str}.\n"
        )

        history_lines = []
        for h in (thread_history or [])[-10:]:
            speaker = "SHALIACH" if h.get("role") == "assistant" else "PROSPECT"
            history_lines.append(f"{speaker}: {h.get('content', '')}")
        history_text = "\n".join(history_lines)[-1800:]

        user_prompt = (
            f"CHANNEL: {channel}\n"
            f"PROSPECT FIRST NAME: {prospect_label}\n"
            f"BUSINESS NAME: {biz_name or 'Unknown (inbound WhatsApp contact)'}\n"
            f"INDUSTRY/CATEGORY: {category or 'Not specified yet'}\n"
            f"RESEARCHED DIGITAL GAPS: {json.dumps(opps[:4])}\n"
            f"CONFIRMATION STEP: {is_confirmation_step}\n\n"
            f"VERIFIED KNOWLEDGE BASE:\n{kb_block or 'FixHubTech builds conversion-focused websites, booking portals, and custom web apps.'}\n\n"
            f"RECENT HISTORY:\n{history_text or '(Start of conversation)'}\n\n"
            f"LATEST PROSPECT MESSAGE:\n{prospect_message}\n\n"
            + (
                f"NOTE: Prospect confirmed ownership. Transition naturally with: "
                f"\"Nice! I came across {business_context} and noticed {opp_hint.lower()}. Would you be open to a quick idea?\""
                if is_confirmation_step
                else "Write a natural, helpful salesperson response tailored specifically to their latest message."
            )
        )

        settings = get_settings()
        api_key = getattr(settings, "GROQ_API_KEY", "")
        result_json: dict[str, Any] = {}

        if api_key:
            candidates = [
                getattr(settings, "GROQ_MODEL", "") or "openai/gpt-oss-120b",
                getattr(settings, "GROQ_FALLBACK_MODEL", "") or "openai/gpt-oss-20b",
                "openai/gpt-oss-20b",
                "qwen/qwen3.8-27b",
            ]
            models_to_try: list[str] = []
            for m in candidates:
                if m and m not in models_to_try:
                    models_to_try.append(m)

            async with httpx.AsyncClient(timeout=25.0) as client:
                for model in models_to_try:
                    try:
                        payload: dict[str, Any] = {
                            "model": model,
                            "messages": [
                                {"role": "system", "content": system_prompt},
                                {"role": "user", "content": user_prompt},
                            ],
                            "temperature": 0.45,
                            "max_tokens": 1200,
                            "response_format": {"type": "json_object"},
                        }
                        resp = await client.post(
                            "https://api.groq.com/openai/v1/chat/completions",
                            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                            json=payload,
                        )
                        if resp.status_code in (429, 400, 404, 503):
                            logger.warning(f"Groq sales agent model {model} returned HTTP {resp.status_code}: {resp.text[:250]}")
                            continue
                        if resp.status_code == 200:
                            raw = (resp.json()["choices"][0]["message"].get("content") or "").strip()
                            if not raw:
                                logger.warning(f"Groq sales agent model {model} returned empty content")
                                continue
                            # Strip markdown fences if present
                            fence = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", raw)
                            cleaned_raw = fence.group(1).strip() if fence else raw
                            parsed = json.loads(cleaned_raw)
                            if parsed.get("replyText"):
                                result_json = parsed
                                break
                    except Exception as e:
                        logger.warning(f"Groq sales agent error on {model}: {e}")

        if not result_json.get("replyText"):
            low = (prospect_message or "").lower().strip()
            if is_confirmation_step:
                reply_text = (
                    f"Nice! I came across {business_context} and noticed {opp_hint.lower()}. "
                    f"Would you be open to a quick idea?"
                )
            elif any(w in low for w in ("help", "need", "support", "issue", "problem")):
                reply_text = (
                    f"Of course, {prospect_label} — happy to help! Are you looking to build a new website/web app, "
                    f"redesign an existing one, or set up online bookings/automation for your business?"
                )
            elif any(w in low for w in ("hi", "hello", "hey", "morning", "afternoon", "evening")):
                reply_text = (
                    f"Hey {prospect_label}! Welcome to FixHubTech. What are you currently working on or looking to build so I can point you in the right direction?"
                )
            else:
                reply_text = (
                    f"Got it, {prospect_label}! Could you share a bit more about your business and what you're hoping to get built or improved? "
                    f"I can walk you through options, timelines, and pricing right away."
                )
            result_json = {
                "subject": f"Re: {business_context}",
                "replyText": reply_text,
                "intent": "INTERESTED",
                "confidence": 0.8,
                "proposedStage": "INTERESTED",
                "notes": "Contextual fallback response",
            }

        reply_text = str(result_json.get("replyText") or "").strip()
        intent = str(result_json.get("intent") or "INTERESTED").upper()
        try:
            confidence = float(result_json.get("confidence", 0.85))
        except Exception:
            confidence = 0.85

        guardrail = validate_pricing_guardrails(reply_text, kb_entries)
        escalation = detect_escalation_triggers(
            prospect_message=prospect_message,
            classification=intent,
            guardrail_result=guardrail,
            confidence=confidence,
        )

        # If a pricing guardrail was violated, sanitize the reply so an unapproved lower price is NEVER sent
        if guardrail["blocked"]:
            reply_text = (
                f"Thanks for asking! Standard FixHubTech packages are scoped around your exact requirements "
                f"so you only pay for what moves the needle. I'm routing this directly to Joshua Caleb "
                f"to confirm exact pricing and timeline for {biz_name} shortly."
            )

        return {
            "subject": result_json.get("subject") or f"Re: {biz_name}",
            "replyText": reply_text,
            "intent": intent,
            "confidence": confidence,
            "proposedStage": result_json.get("proposedStage") or ("NEGOTIATION" if escalation["needsEscalation"] else "INTERESTED"),
            "notes": result_json.get("notes") or "",
            "guardrails": guardrail,
            "escalation": escalation,
        }
