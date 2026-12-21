"""
Shaliach AI — Phase 1 Automated Unit & Contract Tests (unittest + pytest compatible).
Runs with zero extra dependencies inside the existing API container:
  python -m unittest discover -s /app/test -v
Covers:
  1. Location parsing (Nigerian districts + International markets)
  2. Live HTML website audit & WhatsApp link extraction
  3. Explainable 0-100 scoring rubric (30/25/25/20 weights, evidence-only commercial scoring, suppression & eligibility)
  4. Configurable targeting defaults & curiosity-first outreach templates
  5. Phone-only lead preservation & multi-field deduplication logic
  6. SQL migration & rollback file presence and idempotency checks
"""

from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock

ROOT = Path(__file__).resolve().parents[1]
# Support running both from repo root (/opt/shaliach) and inside /app container (/app/test)
if (ROOT / "apps" / "api" / "app").exists():
    API_DIR = ROOT / "apps" / "api"
elif (ROOT / "app").exists():
    API_DIR = ROOT
else:
    API_DIR = Path("/app")

if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.enums import CrmStatus, LeadPriority
from app.services.lead_finder import LeadFinderService
from app.services.lead_research import (
    DEFAULT_FOLLOWUP_TEMPLATE,
    DEFAULT_OPENING_TEMPLATE,
    DEFAULT_TARGET_CATEGORIES,
    DEFAULT_TARGET_MARKETS,
    inspect_html_signals,
    parse_location_parts,
    score_business_lead,
)


class TestPhase1DiscoveryAndScoring(unittest.TestCase):
    def test_parse_nigerian_and_international_locations(self):
        vi = parse_location_parts("Victoria Island, Lagos, Nigeria")
        self.assertEqual(vi["city"], "Victoria Island, Lagos")
        self.assertEqual(vi["state"], "Lagos")
        self.assertEqual(vi["country"], "Nigeria")

        abj = parse_location_parts("Maitama, Abuja, Nigeria")
        self.assertEqual(abj["city"], "Maitama, Abuja")
        self.assertEqual(abj["country"], "Nigeria")

        ph = parse_location_parts("Old GRA, Port Harcourt, Nigeria")
        self.assertEqual(ph["country"], "Nigeria")

        us = parse_location_parts("Austin, TX")
        self.assertEqual(us["city"], "Austin")
        self.assertEqual(us["state"], "TX")
        self.assertEqual(us["country"], "United States")

        dubai = parse_location_parts("Downtown Dubai, Dubai, United Arab Emirates")
        self.assertEqual(dubai["country"], "United Arab Emirates")

    def test_html_audit_detects_missing_conversion_signals(self):
        outdated_html = """
        <html>
          <head><title></title></head>
          <body>
            <h2>Welcome to Lagos Bistro</h2>
            <p>Call us to book a table.</p>
          </body>
        </html>
        """
        res = inspect_html_signals(
            html_text=outdated_html,
            final_url="http://lagosbistro.example",
            load_time_ms=3200,
            status_code=200,
        )
        self.assertTrue(res["websiteReachable"])
        self.assertFalse(res["isHttps"])
        self.assertFalse(res["hasMobileViewport"])
        self.assertFalse(res["hasBooking"])
        self.assertFalse(res["hasEnquiryForm"])
        self.assertFalse(res["hasPayment"])
        self.assertEqual(res["loadTimeMs"], 3200)
        self.assertGreaterEqual(len(res["opportunitiesDetected"]), 5)

        button_html = '<html><body><a href="/reserve">Book a Table</a></body></html>'
        btn_res = inspect_html_signals(button_html, "https://lagosbistro.example", 300, 200)
        self.assertTrue(btn_res["hasBooking"])

    def test_html_audit_detects_modern_features_and_whatsapp(self):
        modern_html = """
        <html>
          <head>
            <meta name="viewport" content="width=device-width, initial-scale=1.0" />
            <meta name="description" content="Premier private dental clinic in Ikoyi." />
            <title>Ikoyi Dental Clinic</title>
          </head>
          <body>
            <h1>Ikoyi Dental Clinic</h1>
            <a href="https://calendly.com/ikoyidental/consult">Book Appointment</a>
            <a href="https://wa.me/2348012345678">Chat on WhatsApp</a>
            <form action="/contact"><input name="email" /><input name="message" /></form>
            <script src="https://js.paystack.co/v1/inline.js"></script>
          </body>
        </html>
        """
        res = inspect_html_signals(
            html_text=modern_html,
            final_url="https://ikoyidental.ng",
            load_time_ms=420,
            status_code=200,
        )
        self.assertTrue(res["websiteReachable"])
        self.assertTrue(res["isHttps"])
        self.assertTrue(res["hasMobileViewport"])
        self.assertTrue(res["hasBooking"])
        self.assertTrue(res["hasPayment"])
        self.assertTrue(res["hasEnquiryForm"])
        self.assertTrue(res["hasWhatsAppLink"])
        self.assertEqual(res["extractedWhatsApp"], "2348012345678")
        self.assertTrue(res["seoBasics"]["hasTitle"])
        self.assertTrue(res["seoBasics"]["hasMetaDescription"])

    def test_scoring_rubric_high_priority_restaurant_with_digital_gaps(self):
        research = inspect_html_signals(
            html_text="<html><body><p>Welcome</p></body></html>",
            final_url="http://ikoyigrill.ng",
            load_time_ms=2800,
            status_code=200,
        )
        scored = score_business_lead(
            lead_data={
                "business_name": "Ikoyi Grill",
                "website": "http://ikoyigrill.ng",
                "email": "bookings@ikoyigrill.ng",
                "phone": "+2348099990000",
                "address": "14 Bourdillon Road, Ikoyi",
                "city": "Ikoyi, Lagos",
                "category": "Restaurants and premium dining",
            },
            research=research,
            is_suppressed=False,
        )
        self.assertGreaterEqual(scored["totalScore"], 70)
        self.assertLessEqual(scored["totalScore"], 100)
        self.assertEqual(scored["priority"], LeadPriority.HIGH.value)
        self.assertLessEqual(scored["breakdown"]["digitalOpportunity"]["score"], 30)
        self.assertEqual(scored["breakdown"]["businessFit"]["score"], 25)
        self.assertLessEqual(scored["breakdown"]["commercialPotential"]["score"], 25)
        self.assertEqual(scored["breakdown"]["contactability"]["score"], 16)
        self.assertGreaterEqual(len(scored["reasons"]), 4)

    def test_wealthy_district_alone_does_not_inflate_commercial_potential(self):
        no_web_research = {
            "websiteReachable": False,
            "hasEnquiryForm": False,
            "opportunitiesDetected": ["No website"],
        }
        scored = score_business_lead(
            lead_data={
                "business_name": "Unnamed Lounge",
                "website": "",
                "email": "",
                "phone": "",
                "address": "",
                "city": "Banana Island, Lagos",
                "category": "Lounges and entertainment venues",
            },
            research=no_web_research,
            is_suppressed=False,
        )
        self.assertEqual(scored["breakdown"]["commercialPotential"]["score"], 0)
        self.assertEqual(scored["priority"], LeadPriority.NOT_ELIGIBLE.value)

    def test_suppressed_lead_always_not_eligible_and_zero_score(self):
        research = inspect_html_signals(
            html_text="<html><body><form><input name='email'/></form></body></html>",
            final_url="https://examplehotel.com",
            load_time_ms=300,
            status_code=200,
        )
        scored = score_business_lead(
            lead_data={
                "business_name": "Example Hotel",
                "website": "https://examplehotel.com",
                "email": "gm@examplehotel.com",
                "category": "Hotels and hospitality",
            },
            research=research,
            is_suppressed=True,
        )
        self.assertEqual(scored["priority"], LeadPriority.NOT_ELIGIBLE.value)
        self.assertEqual(scored["totalScore"], 0)

    def test_default_markets_categories_and_templates(self):
        labels = " | ".join(m["label"] for m in DEFAULT_TARGET_MARKETS)
        for required_place in [
            "Victoria Island",
            "Ikoyi",
            "Lekki Phase 1",
            "Banana Island",
            "Ikeja GRA",
            "Oniru",
            "Eko Atlantic",
            "Maitama",
            "Asokoro",
            "Wuse 2",
            "Guzape",
            "Jabi",
            "Old GRA",
            "Peter Odili Road",
            "Trans Amadi",
            "Enugu GRA",
            "United States",
            "United Kingdom",
            "United Arab Emirates",
            "Canada",
            "Australia",
        ]:
            self.assertIn(required_place, labels)

        cats_joined = " | ".join(DEFAULT_TARGET_CATEGORIES).lower()
        for required_cat in [
            "restaurant",
            "hotel",
            "real estate",
            "private clinic",
            "lounge",
            "event",
            "luxury retail",
            "car dealership",
            "construction",
        ]:
            self.assertIn(required_cat, cats_joined)

        rendered_open = DEFAULT_OPENING_TEMPLATE.format(business_name="Nok by Alara")
        self.assertIn("Nok by Alara", rendered_open)
        rendered_follow = DEFAULT_FOLLOWUP_TEMPLATE.format(
            business_name="Nok by Alara",
            opportunity_hint="no online table reservation flow",
        )
        self.assertIn("no online table reservation flow", rendered_follow)

    def test_phase1_enums_and_migration_sql(self):
        self.assertEqual(CrmStatus.RESEARCHED.value, "RESEARCHED")
        self.assertEqual(CrmStatus.QUALIFIED.value, "QUALIFIED")
        self.assertEqual(CrmStatus.OUTREACH_ELIGIBLE.value, "OUTREACH_ELIGIBLE")

        mig_dir = ROOT / "infrastructure" / "migrations"
        if mig_dir.exists():
            up_sql = (mig_dir / "001_phase1_up.sql").read_text(encoding="utf-8")
            down_sql = (mig_dir / "001_phase1_down.sql").read_text(encoding="utf-8")
            self.assertIn("ALTER TABLE leads ALTER COLUMN email DROP NOT NULL", up_sql)
            self.assertIn("ADD COLUMN IF NOT EXISTS lead_score INTEGER", up_sql)
            self.assertIn("ADD COLUMN IF NOT EXISTS research_summary JSONB", up_sql)
            self.assertIn("DROP COLUMN IF EXISTS lead_score", down_sql)
            self.assertIn("DROP COLUMN IF EXISTS research_summary", down_sql)


class TestPhase1PersistenceAndDedupe(unittest.IsolatedAsyncioTestCase):
    async def test_save_leads_preserves_phone_only_leads_and_skips_duplicates(self):
        mock_db = MagicMock()
        mock_db.add = MagicMock()
        mock_db.flush = AsyncMock()
        mock_db.commit = AsyncMock()

        # Simulate: first lead is NOT duplicate, second lead IS duplicate
        not_found = MagicMock()
        not_found.scalar_one_or_none.return_value = None
        already_exists = MagicMock()
        already_exists.scalar_one_or_none.return_value = MagicMock(id="existing-1")

        # execute sequence: LeadList check (None), lead 1 dup check (None), lead 2 dup check (existing)
        mock_db.execute = AsyncMock(side_effect=[not_found, not_found, already_exists])

        finder = LeadFinderService(db=mock_db)
        leads_payload = [
            {
                "business_name": "Eko Lounge",
                "email": None,
                "phone": "+2348011122233",
                "whatsapp_number": "+2348011122233",
                "website": "https://ekolounge.ng",
                "lead_score": 76,
                "priority": "HIGH",
                "website_status": "REACHABLE",
                "research_summary": {"hasEnquiryForm": False},
                "score_breakdown": {},
                "primary_opportunity": "No online booking detected",
            },
            {
                "business_name": "Eko Lounge Duplicate",
                "email": None,
                "phone": "+2348011122233",
                "website": "https://ekolounge.ng",
                "lead_score": 76,
                "priority": "HIGH",
                "research_summary": {"hasEnquiryForm": False},
                "score_breakdown": {},
            },
        ]
        saved = await finder._save_leads_to_db(
            leads_payload,
            niche="lounges and entertainment venues",
            location="Victoria Island, Lagos, Nigeria",
        )
        self.assertEqual(saved, 1)
        # First lead + LeadList added
        added_leads = [c.args[0] for c in mock_db.add.call_args_list if hasattr(c.args[0], "crm_status")]
        self.assertEqual(len(added_leads), 1)
        self.assertIsNone(added_leads[0].email)
        self.assertEqual(added_leads[0].country, "Nigeria")
        self.assertEqual(added_leads[0].crm_status, CrmStatus.QUALIFIED.value)


if __name__ == "__main__":
    unittest.main()
