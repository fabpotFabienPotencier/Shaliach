"""
Shaliach AI — Multi-Platform Social Business Lead Scraper.
Discovers real operating businesses on Instagram, TikTok, Twitter/X, YouTube, and LinkedIn
(restaurants, lounges, hotels, salons, clinics, boutiques, real estate, car dealers, event centres)
that publish a public contact email, phone, or WhatsApp link in their bio.
Zero social logins, zero account risk.
"""

import asyncio
from datetime import datetime, timezone
import html
import logging
import re
import urllib.parse
from typing import Any
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.lead import Lead
from ..models.suppression import SuppressionEntry
from ..enums import ValidationStatus, CrmStatus

logger = logging.getLogger("shaliach.social_scraper")

# Platforms configuration with URL match patterns and site constraints
SOCIAL_PLATFORMS = {
    "instagram": {
        "name": "Instagram",
        "domain": "instagram.com",
        "site_query": "site:instagram.com",
        "url_pattern": re.compile(r"https?://(?:www\.)?instagram\.com/([a-zA-Z0-9_.-]+)/?", re.IGNORECASE),
        "excluded_paths": {"p", "reel", "reels", "explore", "stories", "accounts", "direct", "about", "legal", "developer", "tv"},
        "icon": "📸",
    },
    "tiktok": {
        "name": "TikTok",
        "domain": "tiktok.com",
        "site_query": "site:tiktok.com/@",
        "url_pattern": re.compile(r"https?://(?:www\.)?tiktok\.com/@([a-zA-Z0-9_.-]+)", re.IGNORECASE),
        "excluded_paths": {"tag", "video", "discover", "music", "live", "about"},
        "icon": "🎵",
    },
    "twitter": {
        "name": "Twitter / X",
        "domain": "twitter.com",
        "site_query": "(site:twitter.com OR site:x.com)",
        "url_pattern": re.compile(r"https?://(?:www\.)?(?:twitter|x)\.com/([a-zA-Z0-9_]+)/?", re.IGNORECASE),
        "excluded_paths": {"intent", "search", "home", "explore", "hashtag", "i", "settings", "login", "signup"},
        "icon": "🐦",
    },
    "youtube": {
        "name": "YouTube",
        "domain": "youtube.com",
        "site_query": "site:youtube.com",
        "url_pattern": re.compile(r"https?://(?:www\.)?youtube\.com/(?:@|c/|channel/|user/)?([a-zA-Z0-9_.-]+)/?", re.IGNORECASE),
        "excluded_paths": {"watch", "playlist", "feed", "results", "shorts", "about", "live"},
        "icon": "▶️",
    },
    "linkedin": {
        "name": "LinkedIn",
        "domain": "linkedin.com",
        "site_query": "site:linkedin.com/in/",
        "url_pattern": re.compile(r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/in/([a-zA-Z0-9_-]+)/?", re.IGNORECASE),
        "excluded_paths": {"dir", "jobs", "pulse", "company"},
        "icon": "💼",
    },
}

BUSINESS_BIO_KEYWORDS = [
    '"whatsapp"',
    '"bookings"',
    '"book now"',
    '"order now"',
    '"reservations"',
    '"dm to order"',
    '"link in bio"',
    '"menu"',
    '"call us"',
]

# Retained alias for backwards compatibility with any legacy imports
COLLAB_KEYWORDS = BUSINESS_BIO_KEYWORDS

PHONE_REGEX = re.compile(r"(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{2,4}\)?[-.\s]?\d{3,4}[-.\s]?\d{3,4})")

def _normalize_social_phone(raw: str | None) -> str | None:
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    if 10 <= len(digits) <= 15:
        return f"+{digits}"
    return None

EMAIL_PROVIDERS = [
    '"@gmail.com"',
    '"@outlook.com"',
    '"@yahoo.com"',
    '"@icloud.com"',
    '"@hotmail.com"',
]

SYSTEM_EMAIL_PREFIXES = {
    "support", "help", "info", "admin", "contact", "privacy", "press",
    "legal", "security", "jobs", "careers", "billing", "abuse", "noreply",
    "no-reply", "notification", "postmaster", "root",
}

SYSTEM_EMAIL_DOMAINS = {
    "instagram.com", "facebook.com", "tiktok.com", "twitter.com", "x.com",
    "youtube.com", "google.com", "linkedin.com", "apple.com", "microsoft.com",
    "sentry.io", "cloudflare.com", "github.com", "wix.com", "wordpress.org"
}

EMAIL_REGEX = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")


class SocialScraperService:
    def __init__(self, db: AsyncSession | None = None):
        self.db = db
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }

    async def discover_social_leads(
        self,
        niche: str = "restaurant",
        platform_key: str = "all",
        limit: int = 10,
        save_to_db: bool = True,
        page: int = 1,
        location: str = "",
    ) -> dict[str, Any]:
        """
        Discovers real operating businesses on social media matching niche + optional city.
        Extracts public emails and/or WhatsApp/phone numbers from bios & snippets.
        """
        platforms_to_search = (
            list(SOCIAL_PLATFORMS.keys())
            if platform_key.lower() == "all"
            else [platform_key.lower()] if platform_key.lower() in SOCIAL_PLATFORMS else ["instagram"]
        )

        all_candidates: list[dict[str, Any]] = []

        for pkey in platforms_to_search:
            p_conf = SOCIAL_PLATFORMS[pkey]
            p_name = p_conf["name"]
            logger.info(f"Scanning {p_name} for '{niche}' businesses in '{location or 'global'}' (page {page})...")

            try:
                candidates = await self._search_platform(pkey, niche, target_count=limit * 2, page=page, location=location)
                all_candidates.extend(candidates)
            except Exception as e:
                logger.warning(f"Error scanning {p_name}: {e}")

        # Deduplicate candidates by email or phone/WhatsApp or handle
        unique_leads: list[dict[str, Any]] = []
        seen_keys: set[str] = set()

        for cand in all_candidates:
            email = (cand.get("email") or "").lower().strip()
            phone = (cand.get("whatsapp_number") or cand.get("phone") or "").strip()
            handle = (cand.get("handle") or "").lower().strip()
            key = f"e:{email}" if email else f"p:{phone}" if phone else f"h:{cand.get('platform_key')}:{handle}"
            if not (email or phone) or key in seen_keys:
                continue
            seen_keys.add(key)
            unique_leads.append(cand)

        logger.info(f"Social Business Scraper discovered {len(unique_leads)} unique businesses.")

        saved_count = 0
        if save_to_db and self.db:
            saved_count = await self._save_leads_to_db(unique_leads[:limit], location=location)

        return {
            "success": True,
            "niche": niche,
            "location": location,
            "platform": platform_key,
            "totalFound": len(unique_leads),
            "savedToDatabase": saved_count,
            "leads": unique_leads[:limit],
        }

    def _extract_lead_from_data(
        self,
        target_url: str,
        title: str,
        snippet: str,
        platform_key: str,
        niche: str,
    ) -> dict[str, Any] | None:
        """Extract a structured social media business lead (email and/or phone/WhatsApp)."""
        p_conf = SOCIAL_PLATFORMS[platform_key]
        url_pattern = p_conf["url_pattern"]
        excluded = p_conf["excluded_paths"]

        if not target_url:
            return None

        clean_url = target_url.split("?")[0].rstrip("/")
        match = url_pattern.search(clean_url)
        if not match:
            match = url_pattern.search(target_url)
            if not match:
                return None

        raw_handle = match.group(1).strip("/").strip()
        if not raw_handle or raw_handle.lower() in excluded:
            return None

        clean_handle = f"@{raw_handle.lstrip('@')}"
        clean_title = re.sub(r'<[^>]+>', '', title or "").strip()
        clean_snippet = re.sub(r'<[^>]+>', '', snippet or "").strip()
        combined_text = f"{clean_title} {clean_snippet}"

        email_match = self._extract_clean_email(combined_text)
        wa_match = None
        wa_link_m = re.search(r"wa\.me/(\+?\d{10,15})", combined_text, re.IGNORECASE)
        if wa_link_m:
            wa_match = _normalize_social_phone(wa_link_m.group(1))
        phone_match = wa_match
        if not phone_match:
            for pm in PHONE_REGEX.findall(combined_text):
                norm_p = _normalize_social_phone(pm)
                if norm_p:
                    phone_match = norm_p
                    break

        if not email_match and not phone_match:
            return None

        display_name = clean_handle
        if " - " in clean_title:
            display_name = clean_title.split(" - ")[0].strip()
        elif " | " in clean_title:
            display_name = clean_title.split(" | ")[0].strip()
        elif "•" in clean_title:
            display_name = clean_title.split("•")[0].strip()
        elif "(@" in clean_title:
            display_name = clean_title.split("(@")[0].strip()

        if any(term in display_name.lower() for term in ["instagram", "tiktok", "twitter", "x.com", "youtube", "linkedin"]):
            display_name = clean_handle

        # Lightweight signal detection from social bio snippet for sharper curiosity outreach
        lower_snip = combined_text.lower()
        bio_signals: list[str] = []
        if any(k in lower_snip for k in ("dm to order", "dm for price", "dm for booking", "dm to book")):
            bio_signals.append("takes orders/bookings manually via DMs")
        if "linktr.ee" in lower_snip or "linktree" in lower_snip:
            bio_signals.append("uses a generic Linktree instead of a direct ordering/booking site")
        if any(k in lower_snip for k in ("whatsapp", "wa.me")):
            bio_signals.append("directs customers to WhatsApp")
        if any(k in lower_snip for k in ("menu", "dine in", "delivery", "takeout", "reservations")):
            bio_signals.append("serves dine-in/delivery customers directly")

        return {
            "handle": clean_handle,
            "business_name": display_name or clean_handle,
            "first_name": "",
            "email": email_match or "",
            "phone": phone_match,
            "whatsapp_number": wa_match or phone_match,
            "website": clean_url,
            "platform": p_conf["name"],
            "platform_key": platform_key,
            "bio_snippet": clean_snippet[:350],
            "bio_signals": bio_signals,
            "niche": niche.title(),
        }

    async def _query_serper(self, platform_key: str, niche: str, target_count: int, api_key: str, page: int = 1, location: str = "") -> list[dict[str, Any]]:
        """Query Serper.dev Google Search API for active local/global businesses on social media."""
        clean_key = (api_key or "").strip().strip('"').strip("'")
        if not clean_key or len(clean_key) < 15 or "your_" in clean_key.lower():
            return []

        p_conf = SOCIAL_PLATFORMS[platform_key]
        site_filter = p_conf["site_query"]
        clean_niche = niche.replace('"', '').strip()
        loc_part = f'"{location.strip()}"' if location.strip() else ""

        # Rotate high-intent business bio keywords per page instead of 'collab'
        intent_terms = [
            '("whatsapp" OR "dm to order" OR "bookings")',
            '("reservations" OR "order now" OR "menu")',
            '("link in bio" OR "linktr.ee" OR "book now")',
            '("@gmail.com" OR "@yahoo.com" OR "call us")',
        ]
        intent_q = intent_terms[(page - 1) % len(intent_terms)]
        search_query = f"{site_filter} {clean_niche} {loc_part} {intent_q}".strip()

        results: list[dict[str, Any]] = []
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://google.serper.dev/search",
                    headers={"X-API-KEY": clean_key, "Content-Type": "application/json"},
                    json={"q": search_query, "num": 10, "page": page},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    for item in data.get("organic", []):
                        lead = self._extract_lead_from_data(
                            target_url=item.get("link", ""),
                            title=item.get("title", ""),
                            snippet=item.get("snippet", ""),
                            platform_key=platform_key,
                            niche=niche,
                        )
                        if lead:
                            results.append(lead)
                else:
                    logger.warning(f"Serper API returned HTTP {resp.status_code}: {resp.text[:120]}")
        except Exception as e:
            logger.warning(f"Serper Google Search query error: {e}")

        return results

    async def _query_ddg_lite(self, platform_key: str, niche: str, target_count: int, page: int = 1, location: str = "") -> list[dict[str, Any]]:
        """Query DuckDuckGo Lite for active businesses on social media."""
        p_conf = SOCIAL_PLATFORMS[platform_key]
        site_filter = p_conf["site_query"]
        clean_niche = niche.replace('"', '').strip()
        loc_part = f'"{location.strip()}"' if location.strip() else ""
        search_query = f'{site_filter} {clean_niche} {loc_part} ("dm to order" OR "whatsapp" OR "reservations" OR "book now" OR "order now")'
        offset = max(0, (page - 1) * 30)

        results: list[dict[str, Any]] = []
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                resp = await client.post(
                    "https://lite.duckduckgo.com/lite/",
                    data={"q": search_query, "s": str(offset), "dc": str(offset)},
                    headers=self.headers,
                )
                if resp.status_code == 200:
                    html_content = resp.text
                    matches = re.findall(
                        r'<a[^>]+class="result-link"[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a>[\s\S]*?<td[^>]+class="result-snippet"[^>]*>([\s\S]*?)</td>',
                        html_content,
                        re.IGNORECASE,
                    )
                    for raw_href, raw_title, raw_snippet in matches:
                        target_url = None
                        uddg_match = re.search(r'[?&]uddg=([^&]+)', raw_href)
                        if uddg_match:
                            target_url = urllib.parse.unquote(uddg_match.group(1))
                        elif raw_href.startswith("http"):
                            target_url = raw_href

                        lead = self._extract_lead_from_data(target_url, raw_title, raw_snippet, platform_key, niche)
                        if lead:
                            results.append(lead)
                else:
                    logger.warning(f"DDG Lite returned HTTP {resp.status_code}")
        except Exception as e:
            logger.warning(f"DDG Lite query error: {e}")

        return results

    async def _query_yahoo(self, platform_key: str, niche: str, target_count: int, page: int = 1) -> list[dict[str, Any]]:
        """Query Yahoo Search with offset pagination."""
        p_conf = SOCIAL_PLATFORMS[platform_key]
        site_filter = p_conf["site_query"]
        clean_niche = niche.replace('"', '').strip()
        search_query = f'{site_filter} {clean_niche} collab gmail.com'
        offset = max(1, (page - 1) * 10 + 1)
        url = f"https://search.yahoo.com/search?p={urllib.parse.quote(search_query)}&b={offset}"

        results: list[dict[str, Any]] = []
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                resp = await client.get(url, headers=self.headers)
                if resp.status_code == 200:
                    html_content = resp.text
                    matches = re.findall(
                        r'<a[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a>[\s\S]*?<div[^>]+class="compText[^"]*"[^>]*>([\s\S]*?)</div>',
                        html_content,
                        re.IGNORECASE,
                    )
                    for raw_href, raw_title, raw_snippet in matches:
                        target_url = raw_href
                        ru_match = re.search(r'/RU=([^/]+)/', raw_href)
                        if ru_match:
                            target_url = urllib.parse.unquote(ru_match.group(1))

                        lead = self._extract_lead_from_data(target_url, raw_title, raw_snippet, platform_key, niche)
                        if lead:
                            results.append(lead)
        except Exception as e:
            logger.warning(f"Yahoo search error: {e}")

        return results

    async def _query_ddg_html(self, platform_key: str, niche: str, target_count: int, page: int = 1) -> list[dict[str, Any]]:
        """Query DuckDuckGo standard HTML interface with offset."""
        p_conf = SOCIAL_PLATFORMS[platform_key]
        site_filter = p_conf["site_query"]
        clean_niche = niche.replace('"', '').strip()
        search_query = f'{site_filter} {clean_niche} ("open for collab" OR "business inquiries" OR "for collabs" OR "inquiries:") ("@gmail.com" OR "@outlook.com" OR "@yahoo.com")'
        offset = max(0, (page - 1) * 30)
        url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(search_query)}&s={offset}&dc={offset}"

        results: list[dict[str, Any]] = []
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(url, headers=self.headers)
                if resp.status_code == 200:
                    matches = re.findall(
                        r'<div[^>]+class="result__body"[^>]*>[\s\S]*?<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a>[\s\S]*?<a[^>]+class="result__snippet"[^>]*>([\s\S]*?)</a>',
                        resp.text,
                        re.IGNORECASE,
                    )
                    for raw_href, raw_title, raw_snippet in matches:
                        target_url = None
                        uddg_match = re.search(r'[?&]uddg=([^&]+)', raw_href)
                        if uddg_match:
                            target_url = urllib.parse.unquote(uddg_match.group(1))
                        elif raw_href.startswith("http"):
                            target_url = raw_href

                        lead = self._extract_lead_from_data(target_url, raw_title, raw_snippet, platform_key, niche)
                        if lead:
                            results.append(lead)
                else:
                    logger.warning(f"DuckDuckGo search returned HTTP {resp.status_code}")
        except Exception as e:
            logger.warning(f"DuckDuckGo search error: {e}")

        return results

    async def _search_platform(self, platform_key: str, niche: str, target_count: int, page: int = 1, location: str = "") -> list[dict[str, Any]]:
        """Queries multiple search engines in resilient cascade order for social media businesses."""
        p_conf = SOCIAL_PLATFORMS[platform_key]
        clean_niche = niche.replace('"', '').strip()

        # 1. Primary Engine: Serper Google Search (Fast, authoritative)
        serper_key = None
        try:
            from ..config import get_settings
            serper_key = get_settings().SERPER_API_KEY
        except Exception:
            pass
        if not serper_key:
            import os
            serper_key = os.environ.get("SERPER_API_KEY")

        cleaned_key = (serper_key or "").strip().strip('"').strip("'")
        if cleaned_key and len(cleaned_key) >= 15 and "your_" not in cleaned_key.lower():
            results = await self._query_serper(platform_key, clean_niche, target_count, cleaned_key, page=page, location=location)
            if results:
                logger.info(f"Serper found {len(results)} social businesses on {p_conf['name']} (page {page}).")
                return results[:target_count]

        # 2. Free Engine Fallback: DuckDuckGo Lite
        lite_results = await self._query_ddg_lite(platform_key, clean_niche, target_count, page=page, location=location)
        if lite_results:
            logger.info(f"DDG Lite found {len(lite_results)} social businesses on {p_conf['name']} (page {page}).")
            return lite_results[:target_count]

        # 3. Free Engine Fallback: Yahoo Search
        yahoo_results = await self._query_yahoo(platform_key, clean_niche, target_count, page=page)
        if yahoo_results:
            return yahoo_results[:target_count]

        # 4. Final Engine Fallback: DuckDuckGo standard HTML
        ddg_results = await self._query_ddg_html(platform_key, clean_niche, target_count, page=page)
        if ddg_results:
            return ddg_results[:target_count]

        return []

    def _extract_clean_email(self, text: str) -> str | None:
        """Extracts and verifies an email address from snippet text."""
        emails = EMAIL_REGEX.findall(text)
        for email in emails:
            e = email.lower().strip(".,;:()<>\"' ")
            if not e or "@" not in e:
                continue

            user_part, domain_part = e.split("@", 1)

            # Check if domain is blocked or system
            if domain_part in SYSTEM_EMAIL_DOMAINS:
                continue

            # Check if system prefix
            if user_part in SYSTEM_EMAIL_PREFIXES:
                continue

            # Check for invalid image/script artifacts
            if any(e.endswith(ext) for ext in [".png", ".jpg", ".jpeg", ".gif", ".svg", ".css", ".js"]):
                continue

            # Must have valid TLD
            if "." not in domain_part or len(domain_part.split(".")[-1]) < 2:
                continue

            return e

        return None

    async def _save_leads_to_db(self, leads: list[dict[str, Any]], location: str = "") -> int:
        """Inserts unique social media business leads into PostgreSQL with full deduplication."""
        if not self.db or not leads:
            return 0

        saved_count = 0
        loc_parts = [p.strip() for p in location.split(",") if p.strip()]
        city_val = loc_parts[0] if loc_parts else None
        country_val = loc_parts[-1] if len(loc_parts) >= 2 else None

        try:
            for item in leads:
                email = (item.get("email") or "").lower().strip() or None
                phone = item.get("phone") or None
                wa_num = item.get("whatsapp_number") or phone
                if not email and not wa_num:
                    continue

                if email:
                    existing = await self.db.execute(
                        select(Lead.id).where(Lead.normalized_email == email).limit(1)
                    )
                    if existing.scalar_one_or_none():
                        continue
                    suppressed = await self.db.execute(
                        select(SuppressionEntry.id).where(SuppressionEntry.normalized_email == email).limit(1)
                    )
                    if suppressed.scalar_one_or_none():
                        continue
                elif wa_num:
                    existing = await self.db.execute(
                        select(Lead.id).where(Lead.whatsapp_number == wa_num).limit(1)
                    )
                    if existing.scalar_one_or_none():
                        continue

                platform_name = item.get("platform", "Social")
                platform_key = item.get("platform_key", "social")
                handle = item.get("handle") or item.get("business_name")
                biz_name = item.get("business_name") or handle
                niche_title = item.get("niche") or "Local Business"
                signals = item.get("bio_signals") or []
                opp_list = signals if signals else ["connects social media inquiries to a direct booking/ordering & WhatsApp automation system"]

                lead = Lead(
                    business_name=biz_name,
                    first_name=None,
                    email=email,
                    normalized_email=email,
                    phone=phone,
                    whatsapp_number=wa_num,
                    website=item.get("website"),
                    city=city_val,
                    country=country_val,
                    category=niche_title,
                    source=f"social_biz_{platform_key}",
                    research_summary={
                        "socialHandle": handle,
                        "platform": platform_name,
                        "opportunitiesDetected": opp_list,
                    },
                    notes=f"Social Handle: {handle} ({platform_name})\nBio: {item.get('bio_snippet', '')}",
                    validation_status=ValidationStatus.VALID.value,
                    crm_status=CrmStatus.RESEARCHED.value,
                )
                self.db.add(lead)
                saved_count += 1

            if saved_count > 0:
                await self.db.commit()
                logger.info(f"Committed {saved_count} new social business leads to database.")

        except Exception as e:
            await self.db.rollback()
            logger.error(f"Error saving social business leads to database: {e}")

        return saved_count
