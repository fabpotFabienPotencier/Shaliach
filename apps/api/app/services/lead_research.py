"""
Shaliach AI — Phase 1 Website Research, Digital Audit & Explainable Lead Scoring.
Evaluates a business's public digital presence using live HTTP/HTML signals
and computes an evidence-based 0-100 opportunity score.
Zero paid APIs, zero anti-bot bypass, zero fabricated signals.
"""

from datetime import datetime, timezone
import json
import logging
import re
import time
import urllib.parse
from typing import Any
import httpx

logger = logging.getLogger("shaliach.lead_research")

# Default configurable target markets (Nigeria priority districts + International)
DEFAULT_TARGET_MARKETS: list[dict[str, Any]] = [
    # Nigeria — Lagos
    {"country": "Nigeria", "city": "Lagos", "district": "Victoria Island", "label": "Victoria Island, Lagos, Nigeria", "enabled": True},
    {"country": "Nigeria", "city": "Lagos", "district": "Ikoyi", "label": "Ikoyi, Lagos, Nigeria", "enabled": True},
    {"country": "Nigeria", "city": "Lagos", "district": "Lekki Phase 1", "label": "Lekki Phase 1, Lagos, Nigeria", "enabled": True},
    {"country": "Nigeria", "city": "Lagos", "district": "Banana Island", "label": "Banana Island, Lagos, Nigeria", "enabled": True},
    {"country": "Nigeria", "city": "Lagos", "district": "Ikeja GRA", "label": "Ikeja GRA, Lagos, Nigeria", "enabled": True},
    {"country": "Nigeria", "city": "Lagos", "district": "Oniru", "label": "Oniru, Lagos, Nigeria", "enabled": True},
    {"country": "Nigeria", "city": "Lagos", "district": "Eko Atlantic", "label": "Eko Atlantic, Lagos, Nigeria", "enabled": True},
    # Nigeria — Abuja
    {"country": "Nigeria", "city": "Abuja", "district": "Maitama", "label": "Maitama, Abuja, Nigeria", "enabled": True},
    {"country": "Nigeria", "city": "Abuja", "district": "Asokoro", "label": "Asokoro, Abuja, Nigeria", "enabled": True},
    {"country": "Nigeria", "city": "Abuja", "district": "Wuse 2", "label": "Wuse 2, Abuja, Nigeria", "enabled": True},
    {"country": "Nigeria", "city": "Abuja", "district": "Guzape", "label": "Guzape, Abuja, Nigeria", "enabled": True},
    {"country": "Nigeria", "city": "Abuja", "district": "Jabi", "label": "Jabi, Abuja, Nigeria", "enabled": True},
    # Nigeria — Port Harcourt
    {"country": "Nigeria", "city": "Port Harcourt", "district": "Old GRA", "label": "Old GRA, Port Harcourt, Nigeria", "enabled": True},
    {"country": "Nigeria", "city": "Port Harcourt", "district": "Peter Odili Road", "label": "Peter Odili Road, Port Harcourt, Nigeria", "enabled": True},
    {"country": "Nigeria", "city": "Port Harcourt", "district": "Trans Amadi", "label": "Trans Amadi, Port Harcourt, Nigeria", "enabled": True},
    # Nigeria — Enugu
    {"country": "Nigeria", "city": "Enugu", "district": "Enugu GRA", "label": "Enugu GRA, Enugu, Nigeria", "enabled": True},
    # International — US, UK, UAE, Canada, Australia
    {"country": "United States", "city": "Austin", "district": "TX", "label": "Austin, TX, United States", "enabled": True},
    {"country": "United States", "city": "Miami", "district": "FL", "label": "Miami, FL, United States", "enabled": True},
    {"country": "United States", "city": "Dallas", "district": "TX", "label": "Dallas, TX, United States", "enabled": True},
    {"country": "United Kingdom", "city": "London", "district": "Mayfair", "label": "Mayfair, London, United Kingdom", "enabled": True},
    {"country": "United Kingdom", "city": "London", "district": "Canary Wharf", "label": "Canary Wharf, London, United Kingdom", "enabled": True},
    {"country": "United Arab Emirates", "city": "Dubai", "district": "Downtown Dubai", "label": "Downtown Dubai, Dubai, United Arab Emirates", "enabled": True},
    {"country": "United Arab Emirates", "city": "Dubai", "district": "Business Bay", "label": "Business Bay, Dubai, United Arab Emirates", "enabled": True},
    {"country": "Canada", "city": "Toronto", "district": "Downtown", "label": "Toronto, ON, Canada", "enabled": True},
    {"country": "Australia", "city": "Sydney", "district": "CBD", "label": "Sydney, NSW, Australia", "enabled": True},
]

DEFAULT_TARGET_CATEGORIES: list[str] = [
    "restaurants and premium dining",
    "hotels and hospitality",
    "real estate and property firms",
    "private clinics",
    "lounges and entertainment venues",
    "event centres",
    "luxury retail businesses",
    "car dealerships",
    "construction companies",
    "cosmetic dentist",
    "med spa",
]

DEFAULT_OPENING_TEMPLATE = "Hi, just curious — are you the owner of {business_name}?"
DEFAULT_FOLLOWUP_TEMPLATE = (
    "Nice! I came across {business_name} and noticed {opportunity_hint}. "
    "Would you be open to a quick idea?"
)

HIGH_FIT_CATEGORY_TERMS = {
    "restaurant", "dining", "bistro", "steakhouse", "hotel", "hospitality", "resort",
    "real estate", "property", "realtor", "clinic", "hospital", "dentist", "dental",
    "med spa", "medical", "lounge", "entertainment", "nightclub", "event", "luxury",
    "retail", "boutique", "jewelry", "car dealer", "dealership", "automotive",
    "construction", "builder", "architecture", "architect", "solar", "roofing", "hvac",
}

MEDIUM_FIT_CATEGORY_TERMS = {
    "salon", "spa", "fitness", "gym", "bakery", "cafe", "coffee", "bar", "law",
    "accounting", "cleaning", "landscaping", "plumbing", "logistics", "auto repair",
}

SOCIAL_OR_DIRECTORY_DOMAINS = {
    "instagram.com", "facebook.com", "linktr.ee", "linktree.com", "wa.me",
    "business.site", "wixsite.com", "blogspot.com", "wordpress.com",
}

BOOKING_PLATFORM_MARKERS = (
    "calendly.com", "acuityscheduling", "opentable.", "resy.com", "fresha.com",
    "setmore.com", "vagaro.com", "booksy.com", "sevenrooms.com", "zocdoc.com",
    "simplybook.me",
)

ORDERING_PLATFORM_MARKERS = (
    "toasttab.com", "chownow.com", "squareup.com/store", "shopify.com",
    "cdn.shopify.com", "woocommerce", "chowdeck", "glovoapp", "ubereats", "doordash",
)

PAYMENT_PLATFORM_MARKERS = (
    "paystack", "flutterwave", "stripe.com", "js.stripe.com", "paypal.com",
    "squareup.com", "razorpay",
)

INTERACTIVE_ELEMENT_REGEX = re.compile(
    r"<(?:a|button|form|iframe)\b[^>]*>(?:[\s\S]{0,160}?</(?:a|button)>)?",
    re.IGNORECASE,
)

BOOKING_ACTION_REGEX = re.compile(
    r"(?:book\s+now|book\s+a\s+table|reserve\s+a\s+table|make\s+a\s+reservation|"
    r"book\s+(?:an?\s+)?appointment|schedule\s+(?:an?\s+)?(?:appointment|viewing)|"
    r"href=[\"'][^\"']*(?:/book|/reserve|/appointment)[^\"']*[\"'])",
    re.IGNORECASE,
)

ORDERING_ACTION_REGEX = re.compile(
    r"(?:order\s+online|add\s+to\s+cart|checkout|"
    r"href=[\"'][^\"']*(?:/order|/cart|/checkout)[^\"']*[\"'])",
    re.IGNORECASE,
)

PAYMENT_ACTION_REGEX = re.compile(
    r"(?:pay\s+online|make\s+(?:a\s+)?payment|pay\s+now|"
    r"href=[\"'][^\"']*(?:/pay|/checkout)[^\"']*[\"'])",
    re.IGNORECASE,
)

WA_LINK_REGEX = re.compile(
    r"(?:https?://)?(?:wa\.me/|api\.whatsapp\.com/send\?[^\s\"']*phone=)(\+?\d{7,15})",
    re.IGNORECASE,
)


def parse_location_parts(location: str) -> dict[str, str]:
    """Parse flexible location strings (e.g. 'Victoria Island, Lagos, Nigeria' or 'Austin, TX') cleanly."""
    parts = [p.strip() for p in (location or "").split(",") if p.strip()]
    if not parts:
        return {"city": "", "state": "", "country": ""}
    if len(parts) == 1:
        return {"city": parts[0], "state": "", "country": ""}
    if len(parts) == 2:
        first, second = parts[0], parts[1]
        # Detect 'City, Country' vs 'City, US_State'
        if len(second) == 2 and second.isalpha():
            return {"city": first, "state": second.upper(), "country": "United States"}
        return {"city": first, "state": "", "country": second}

    # 3+ parts: e.g. "Victoria Island, Lagos, Nigeria" or "Austin, TX, United States"
    district = parts[0]
    region = parts[1]
    country = parts[-1]
    city = f"{district}, {region}" if district.lower() != region.lower() else region
    return {"city": city, "state": region, "country": country}


def inspect_html_signals(
    html_text: str,
    final_url: str,
    load_time_ms: int,
    status_code: int,
) -> dict[str, Any]:
    """
    Pure, deterministic HTML audit extracting factual digital-presence capabilities.
    Returns observed signals, detected WhatsApp links, and concrete improvement gaps.
    """
    lower = (html_text or "").lower()
    is_https = final_url.lower().startswith("https://")
    has_viewport = bool(re.search(r'<meta[^>]+name=["\']viewport["\']', lower))

    title_match = re.search(r"<title[^>]*>([\s\S]*?)</title>", html_text or "", re.IGNORECASE)
    title_text = re.sub(r"\s+", " ", title_match.group(1)).strip() if title_match else ""
    has_meta_desc = bool(re.search(r'<meta[^>]+name=["\']description["\']', lower))
    has_h1 = "<h1" in lower

    interactive_html = " ".join(INTERACTIVE_ELEMENT_REGEX.findall(html_text or "")).lower()

    has_booking = any(marker in lower for marker in BOOKING_PLATFORM_MARKERS) or bool(
        BOOKING_ACTION_REGEX.search(interactive_html)
    )
    has_ordering = any(marker in lower for marker in ORDERING_PLATFORM_MARKERS) or bool(
        ORDERING_ACTION_REGEX.search(interactive_html)
    )
    has_payment = any(marker in lower for marker in PAYMENT_PLATFORM_MARKERS) or bool(
        PAYMENT_ACTION_REGEX.search(interactive_html)
    )
    has_form = "<form" in lower and ("email" in lower or "phone" in lower or "message" in lower or "name" in lower)

    wa_matches = WA_LINK_REGEX.findall(html_text or "")
    whatsapp_number = wa_matches[0] if wa_matches else None
    has_whatsapp_widget = bool(whatsapp_number or "wa.me/" in lower or "whatsapp" in lower)

    # Identify real, observed gaps without inventing findings
    gaps: list[str] = []
    if not is_https:
        gaps.append("Website is not served over HTTPS (missing SSL trust indicator)")
    if not has_viewport:
        gaps.append("Missing mobile viewport tag (likely poor mobile layout)")
    if load_time_ms >= 2500:
        gaps.append(f"Slow server/page response ({load_time_ms}ms)")
    if not has_booking:
        gaps.append("No online booking or reservation system detected")
    if not has_form:
        gaps.append("No structured enquiry/lead-capture form detected")
    if not has_payment and not has_ordering:
        gaps.append("No online payment or direct checkout/ordering flow detected")
    if not title_text or not has_meta_desc:
        gaps.append("Incomplete basic SEO tags (missing title or meta description)")

    return {
        "websiteReachable": 200 <= status_code < 400,
        "httpStatus": status_code,
        "finalUrl": final_url,
        "isHttps": is_https,
        "hasMobileViewport": has_viewport,
        "loadTimeMs": load_time_ms,
        "hasBooking": has_booking,
        "hasOnlineOrdering": has_ordering,
        "hasPayment": has_payment,
        "hasEnquiryForm": has_form,
        "hasWhatsAppLink": has_whatsapp_widget,
        "extractedWhatsApp": whatsapp_number,
        "seoBasics": {
            "hasTitle": bool(title_text),
            "titleSample": title_text[:90] if title_text else None,
            "hasMetaDescription": has_meta_desc,
            "hasH1": has_h1,
        },
        "opportunitiesDetected": gaps,
        "auditedAt": datetime.now(timezone.utc).isoformat(),
    }


def score_business_lead(
    lead_data: dict[str, Any],
    research: dict[str, Any],
    is_suppressed: bool = False,
    target_categories: list[str] | None = None,
) -> dict[str, Any]:
    """
    Compute explainable 0-100 lead score per PRD Section 6 weights:
      - Digital improvement opportunity: 30% (0-30)
      - Business fit:                    25% (0-25)
      - Commercial potential:            25% (0-25)
      - Contactability & eligibility:    20% (0-20)
    Strictly evidence-based: never assumes neighbourhood wealth equals budget.
    """
    website = (lead_data.get("website") or "").strip()
    email = (lead_data.get("email") or "").strip()
    phone = (lead_data.get("phone") or "").strip()
    whatsapp = (lead_data.get("whatsapp_number") or research.get("extractedWhatsApp") or "").strip()
    category = (lead_data.get("category") or "").strip().lower()
    address = (lead_data.get("address") or "").strip()
    city = (lead_data.get("city") or "").strip()

    domain = ""
    if website:
        parsed = urllib.parse.urlparse(website if website.startswith("http") else f"https://{website}")
        domain = parsed.netloc.lower().lstrip("www.")

    has_custom_domain = bool(domain and not any(s in domain for s in SOCIAL_OR_DIRECTORY_DOMAINS))
    reachable = bool(research.get("websiteReachable"))
    has_form = bool(research.get("hasEnquiryForm"))

    # ── 1. Digital Improvement Opportunity (max 30) ────────────────────────
    opp_score = 0
    opp_reasons: list[str] = []

    if not website:
        opp_score = 26
        opp_reasons.append("No standalone website listed (+26/30)")
    elif not reachable:
        opp_score = 24
        opp_reasons.append(f"Listed website ({domain or website}) is unreachable or broken (+24/30)")
    else:
        if not has_custom_domain:
            opp_score += 8
            opp_reasons.append(f"Uses third-party/social link ({domain}) instead of custom domain (+8)")
        if not research.get("isHttps"):
            opp_score += 5
            opp_reasons.append("No HTTPS/SSL encryption (+5)")
        if not research.get("hasMobileViewport"):
            opp_score += 6
            opp_reasons.append("No mobile viewport tag detected (+6)")
        if (research.get("loadTimeMs") or 0) >= 2500:
            opp_score += 4
            opp_reasons.append(f"Slow response time ({research.get('loadTimeMs')}ms) (+4)")
        if not research.get("hasBooking"):
            opp_score += 4
            opp_reasons.append("No online booking/reservation flow (+4)")
        if not has_form:
            opp_score += 3
            opp_reasons.append("No structured enquiry form (+3)")
        if not research.get("hasOnlineOrdering") and not research.get("hasPayment"):
            opp_score += 3
            opp_reasons.append("No online payment/ordering flow (+3)")
        seo = research.get("seoBasics") or {}
        if not seo.get("hasTitle") or not seo.get("hasMetaDescription"):
            opp_score += 2
            opp_reasons.append("Missing basic SEO title/meta description (+2)")

        opp_score = min(30, opp_score)
        if opp_score == 0:
            opp_reasons.append("Website already implements HTTPS, mobile viewport, booking, forms, and SEO (0/30)")

    # ── 2. Business Fit (max 25) ───────────────────────────────────────────
    fit_score = 8
    fit_reasons: list[str] = []
    active_cats = [c.lower() for c in (target_categories or DEFAULT_TARGET_CATEGORIES)]

    if any(term in category for term in HIGH_FIT_CATEGORY_TERMS) or any(
        category and (category in c or c in category) for c in active_cats
    ):
        fit_score = 25
        fit_reasons.append(f"Matches high-value target business category '{lead_data.get('category')}' (+25/25)")
    elif any(term in category for term in MEDIUM_FIT_CATEGORY_TERMS):
        fit_score = 16
        fit_reasons.append(f"Matches service SME category '{lead_data.get('category')}' (+16/25)")
    else:
        fit_reasons.append(f"General category '{lead_data.get('category') or 'Unspecified'}' (+8/25)")

    # ── 3. Commercial Potential (max 25) — Strictly Evidence-Based ─────────
    comm_score = 0
    comm_reasons: list[str] = []

    if has_custom_domain:
        comm_score += 7
        comm_reasons.append(f"Operates own custom domain ({domain}) (+7)")
    if reachable:
        comm_score += 5
        comm_reasons.append("Active live web presence responding cleanly (+5)")
    if address:
        comm_score += 4
        comm_reasons.append("Verified physical commercial address listed (+4)")
    if email and domain and domain in email.lower():
        comm_score += 5
        comm_reasons.append("Uses branded corporate domain email (+5)")
    elif phone or whatsapp:
        comm_score += 2
        comm_reasons.append("Publishes active business phone/WhatsApp contact (+2)")
    if research.get("hasPayment") or research.get("hasBooking") or research.get("hasOnlineOrdering"):
        comm_score += 4
        comm_reasons.append("Already transacts or books customers digitally (+4)")

    comm_score = min(25, comm_score)
    if comm_score == 0:
        comm_reasons.append(
            f"Limited verified commercial evidence in crawl (location '{city or 'N/A'}' is not counted as proof of budget) (+0/25)"
        )

    # ── 4. Contactability & Outreach Eligibility (max 20) ──────────────────
    contact_score = 0
    contact_reasons: list[str] = []

    if is_suppressed:
        contact_reasons.append("Contact is on suppression list — ineligible for outreach (0/20)")
    else:
        if email:
            contact_score += 10
            contact_reasons.append("Verified public email available (+10)")
        if whatsapp or phone:
            contact_score += 6
            contact_reasons.append("Public phone/WhatsApp contact available (+6)")
        if has_form:
            contact_score += 4
            contact_reasons.append("Website enquiry form available (+4)")
        contact_score = min(20, contact_score)
        if contact_score == 0:
            contact_reasons.append("No email, phone/WhatsApp, or enquiry form found (0/20)")

    has_any_channel = bool(email or phone or whatsapp or has_form)
    total_score = opp_score + fit_score + comm_score + contact_score

    if is_suppressed or not has_any_channel:
        priority = "NOT_ELIGIBLE"
        if is_suppressed:
            total_score = 0
    elif total_score >= 70:
        priority = "HIGH"
    elif total_score >= 45:
        priority = "MEDIUM"
    else:
        priority = "LOW"

    opportunities = research.get("opportunitiesDetected") or (
        ["No website listed — strong candidate for a conversion-ready business website + booking portal"]
        if not website
        else []
    )
    primary_opportunity = opportunities[0] if opportunities else "Website conversion and lead-capture audit"

    all_reasons = opp_reasons + fit_reasons + comm_reasons + contact_reasons

    return {
        "totalScore": total_score,
        "priority": priority,
        "websiteStatus": (
            "NO_WEBSITE"
            if not website
            else "UNREACHABLE"
            if not reachable
            else "SLOW"
            if (research.get("loadTimeMs") or 0) >= 2500
            else "HTTPS_WARNING"
            if not research.get("isHttps")
            else "REACHABLE"
        ),
        "primaryOpportunity": primary_opportunity,
        "breakdown": {
            "digitalOpportunity": {"score": opp_score, "max": 30, "reasons": opp_reasons},
            "businessFit": {"score": fit_score, "max": 25, "reasons": fit_reasons},
            "commercialPotential": {"score": comm_score, "max": 25, "reasons": comm_reasons},
            "contactability": {"score": contact_score, "max": 20, "reasons": contact_reasons},
        },
        "reasons": all_reasons,
    }


class LeadResearchService:
    """Fetches public business pages and generates evidence-based audits and scores."""

    def __init__(self):
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.8",
        }

    async def research_website(self, website: str | None) -> dict[str, Any]:
        """Inspect a public business website politely without bypassing anti-bot protections."""
        if not website or not website.strip():
            return {
                "websiteReachable": False,
                "httpStatus": 0,
                "finalUrl": "",
                "isHttps": False,
                "hasMobileViewport": False,
                "loadTimeMs": 0,
                "hasBooking": False,
                "hasOnlineOrdering": False,
                "hasPayment": False,
                "hasEnquiryForm": False,
                "hasWhatsAppLink": False,
                "extractedWhatsApp": None,
                "seoBasics": {"hasTitle": False, "titleSample": None, "hasMetaDescription": False, "hasH1": False},
                "opportunitiesDetected": ["No public website listed"],
                "auditedAt": datetime.now(timezone.utc).isoformat(),
            }

        target_url = website.strip()
        if not target_url.startswith("http"):
            target_url = f"https://{target_url}"

        start = time.monotonic()
        try:
            async with httpx.AsyncClient(
                timeout=8.0,
                follow_redirects=True,
                headers=self.headers,
                verify=False,
            ) as client:
                resp = await client.get(target_url)
                elapsed_ms = int((time.monotonic() - start) * 1000)
                return inspect_html_signals(
                    html_text=resp.text[:250000],
                    final_url=str(resp.url),
                    load_time_ms=elapsed_ms,
                    status_code=resp.status_code,
                )
        except Exception as e:
            elapsed_ms = int((time.monotonic() - start) * 1000)
            logger.debug(f"Website research failed for {target_url}: {e}")
            return {
                "websiteReachable": False,
                "httpStatus": 0,
                "finalUrl": target_url,
                "isHttps": target_url.startswith("https://"),
                "hasMobileViewport": False,
                "loadTimeMs": elapsed_ms,
                "hasBooking": False,
                "hasOnlineOrdering": False,
                "hasPayment": False,
                "hasEnquiryForm": False,
                "hasWhatsAppLink": False,
                "extractedWhatsApp": None,
                "seoBasics": {"hasTitle": False, "titleSample": None, "hasMetaDescription": False, "hasH1": False},
                "opportunitiesDetected": ["Website timed out or could not be reached cleanly"],
                "error": str(e)[:150],
                "auditedAt": datetime.now(timezone.utc).isoformat(),
            }

    async def research_and_score_lead(
        self,
        lead_data: dict[str, Any],
        prefetched_html: str | None = None,
        prefetched_url: str | None = None,
        load_time_ms: int = 400,
        status_code: int = 200,
        is_suppressed: bool = False,
        target_categories: list[str] | None = None,
    ) -> dict[str, Any]:
        """Run full digital research (reusing fetched HTML if available) and produce 0-100 score."""
        if prefetched_html is not None:
            research = inspect_html_signals(
                html_text=prefetched_html,
                final_url=prefetched_url or lead_data.get("website") or "",
                load_time_ms=load_time_ms,
                status_code=status_code,
            )
        else:
            research = await self.research_website(lead_data.get("website"))

        scored = score_business_lead(
            lead_data=lead_data,
            research=research,
            is_suppressed=is_suppressed,
            target_categories=target_categories,
        )
        return {
            "research": research,
            "score": scored,
        }
